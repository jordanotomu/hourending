"""Day-ahead weather: for each delivery day, what the forecast said the morning before.

The result is one continuous hourly series per zone in which every value comes from the last
morning bulletin available before that day's own deadline. Lagged and averaged temperatures are
taken from the same series, so nothing built on it can be newer than the bulletin itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

import numpy as np
import pandas as pd

from hourending import clock
from hourending.zones import ALL_STATIONS, STATIONS, SYSTEM, ZONES

VARIABLES: Final = ("tmp", "dpt", "wsp", "sky")
MODELS: Final = ("GFS", "NBS")

#: Bulletins step every three hours. These offsets, in hours from 00Z on the delivery day, cover
#: every Central hour of it in both winter and summer time.
_STEPS: Final = np.arange(3, 33, 3)

#: Each zone's share of 2018 system load, used to average zone weather into system weather.
ZONE_WEIGHT: Final = {
    "COAST": 0.275,
    "EAST": 0.035,
    "FWEST": 0.065,
    "NORTH": 0.021,
    "NCENT": 0.322,
    "SOUTH": 0.084,
    "SCENT": 0.163,
    "WEST": 0.035,
}


@dataclass(frozen=True)
class DayAheadWeather:
    """`values` has columns (model, variable, zone); `published` is the newest bulletin used."""

    values: pd.DataFrame
    published: pd.Series


def latest_runs(weather: pd.DataFrame, days: list[date]) -> pd.DataFrame:
    """For each delivery day, station and model, the last run public before the deadline."""
    runs = weather[["model", "station", "run", "published"]].drop_duplicates()
    runs = runs.assign(day=(runs["run"].dt.floor("D") + pd.Timedelta(days=1)).dt.tz_localize(None))
    deadlines = pd.DatetimeIndex([clock.deadline(d) for d in days])
    limits = pd.DataFrame({"day": pd.to_datetime(days), "deadline": deadlines})
    runs = runs.merge(limits, on="day", how="inner")
    runs = runs[runs["published"] <= runs["deadline"]]
    return (
        runs.sort_values("run")
        .groupby(["model", "station", "day"], observed=True, as_index=False)
        .last()
    )


def day_ahead(weather: pd.DataFrame, days: list[date]) -> DayAheadWeather:
    """Hourly zone and system weather for `days`, each from its own day-ahead bulletin."""
    chosen = latest_runs(weather, days)
    rows = weather.merge(chosen[["model", "station", "run", "day"]], on=["model", "station", "run"])
    step = (rows["valid"].dt.tz_localize(None) - rows["day"]) / pd.Timedelta(hours=3)
    rows = rows.assign(step=step)
    rows = rows[(rows["step"] % 1 == 0) & rows["step"].between(1, len(_STEPS))]

    day_index = pd.DatetimeIndex(pd.to_datetime(days))
    shape = (len(MODELS), len(VARIABLES), len(days), len(ALL_STATIONS), len(_STEPS))
    cube = np.full(shape, np.nan)
    at = (
        pd.Index(MODELS).get_indexer(pd.Index(rows["model"].astype(str))),
        day_index.get_indexer(pd.DatetimeIndex(rows["day"])),
        pd.Index(ALL_STATIONS).get_indexer(pd.Index(rows["station"].astype(str))),
        rows["step"].to_numpy(dtype=int) - 1,
    )
    for v, variable in enumerate(VARIABLES):
        cube[at[0], v, at[1], at[2], at[3]] = rows[variable].to_numpy(dtype=float)
    cube = _fill_steps(cube)

    # Hour h of the day covers [h-1, h); its weather is read at the midpoint.
    hours = [clock.day_hours(d) for d in days]
    naive = np.concatenate([h.tz_localize(None) for h in hours])
    index = pd.DatetimeIndex(naive).tz_localize("UTC")
    which = np.repeat(np.arange(len(days)), [len(h) for h in hours])
    midpoint = (index.tz_localize(None) - day_index[which]) / pd.Timedelta(hours=1) - 0.5
    position = (np.asarray(midpoint, dtype=float) - _STEPS[0]) / 3
    low = np.clip(np.floor(position).astype(int), 0, len(_STEPS) - 2)
    share = position - low
    hourly = cube[:, :, which, :, low] * (1 - share)[:, None, None, None]
    hourly = hourly + cube[:, :, which, :, low + 1] * share[:, None, None, None]
    # Advanced indexing puts the hour axis first: (hour, model, variable, station).

    columns: dict[tuple[str, str, str], np.ndarray] = {}
    for m, model in enumerate(MODELS):
        for v, variable in enumerate(VARIABLES):
            zones = {}
            for zone in ZONES:
                members = [ALL_STATIONS.index(s) for s in STATIONS[zone]]
                zones[zone] = _mean(hourly[:, m, v, :][:, members], np.ones(len(members)))
                columns[(model, variable, zone)] = zones[zone]
            stack = np.column_stack([zones[z] for z in ZONES])
            weights = np.array([ZONE_WEIGHT[z] for z in ZONES])
            columns[(model, variable, SYSTEM)] = _mean(stack, weights)
    values = pd.DataFrame(columns, index=index.rename("hour"))
    values.columns = pd.MultiIndex.from_tuples(list(columns), names=["model", "variable", "zone"])

    newest = chosen.groupby("day")["published"].max().reindex(day_index)
    published = pd.Series(newest.to_numpy()[which], index=values.index, name="published")
    return DayAheadWeather(values, pd.to_datetime(published, utc=True))


def _fill_steps(cube: np.ndarray) -> np.ndarray:
    """Bridge a single missing three-hour step from its neighbours; leave longer gaps missing."""
    gap = np.isnan(cube[..., 1:-1])
    middle = (cube[..., :-2] + cube[..., 2:]) / 2
    cube[..., 1:-1] = np.where(gap, middle, cube[..., 1:-1])
    return cube


def _mean(values: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Weighted mean over the last axis that ignores missing members."""
    present = ~np.isnan(values)
    total = (present * weights).sum(axis=-1)
    summed = np.where(present, values, 0) @ weights
    out: np.ndarray = np.where(total > 0, summed / np.where(total > 0, total, 1), np.nan)
    return out
