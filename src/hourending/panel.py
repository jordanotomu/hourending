"""Everything the forecaster may read, on a day-by-hour grid.

Rows are Central days and columns are hour-ending 1 to 24. A 23-hour day gets its missing hour by
interpolation and a 25-hour day averages its repeated one, so that "the same hour last week" is
always one array shift. Forecasts are expanded back to the real 23, 24 or 25 hours at the end.

Load is rounded to 1 MW and weather to a tenth, so that a panel read back from the compact copy in
`history/` is identical to one built from raw downloads.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from hourending import clock, dataset, weather
from hourending.zones import SERIES


@dataclass(frozen=True)
class Panel:
    days: list[date]
    load: dict[str, np.ndarray]
    load_published: pd.DatetimeIndex
    weather: dict[tuple[str, str, str], np.ndarray]
    weather_published: pd.DatetimeIndex

    def position(self, day: date) -> int:
        return (day - self.days[0]).days

    def slice(self, first: date, stop: date) -> slice:
        return slice(max(self.position(first), 0), min(self.position(stop), len(self.days)))


def date_range(first: date, stop: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((stop - first).days)]


def to_grid(values: pd.Series, days: list[date]) -> np.ndarray:
    """(days, 24) array from an hourly UTC series."""
    index = pd.DatetimeIndex(values.index)
    table = pd.DataFrame(
        {
            "day": clock.delivery_dates(index),
            "hour": clock.central_hour(index),
            "value": values.to_numpy(),
        }
    )
    grid = table.pivot_table(index="day", columns="hour", values="value", aggfunc="mean")
    out = grid.reindex(index=pd.Index(days), columns=range(1, 25)).to_numpy(dtype=float, copy=True)
    for i, day in enumerate(days):
        if len(clock.day_hours(day)) == 23 and np.isnan(out[i, 2]):
            out[i, 2] = (out[i, 1] + out[i, 3]) / 2
    return out


def from_grid(grid: np.ndarray, days: list[date]) -> pd.Series:
    """Hourly UTC series from a (days, 24) array."""
    parts = []
    for row, day in zip(grid, days, strict=True):
        hours = clock.day_hours(day)
        parts.append(pd.Series(row[np.asarray(clock.central_hour(hours)) - 1], index=hours))
    return pd.concat(parts).rename_axis("hour")


def build(
    load: pd.DataFrame, forecasts: pd.DataFrame, first: date, stop: date, mask_uri: bool = True
) -> Panel:
    """Panel for delivery days in [first, stop). Load may stop earlier; those cells are missing."""
    days = date_range(first, stop)
    ahead = weather.day_ahead(forecasts, days)
    grids = {name: np.round(to_grid(load[name], days)) for name in SERIES if name in load}
    if mask_uri:
        masked = dataset.is_uri(pd.Index(days))
        for grid in grids.values():
            grid[masked] = np.nan
    # `published` is constant within a day, so the first hour speaks for all of them.
    starts = np.cumsum([0, *[len(clock.day_hours(d)) for d in days]])[:-1]
    return Panel(
        days=days,
        load=grids,
        load_published=pd.DatetimeIndex([dataset.load_published(d) for d in days]),
        weather={
            (str(k[0]), str(k[1]), str(k[2])): np.round(to_grid(ahead.values[k], days), 1)
            for k in ahead.values.columns
        },
        weather_published=pd.DatetimeIndex(ahead.published.iloc[starts]),
    )


def to_table(panel: Panel) -> pd.DataFrame:
    """Compact storage: one row per day and hour, tenths of a unit for weather, whole MW for load.

    Missing cells stay missing (nullable integers).
    """
    index = pd.MultiIndex.from_product([panel.days, range(1, 25)], names=["day", "hour"])
    columns: dict[str, pd.Series] = {}
    for name, grid in panel.load.items():
        columns[f"load:{name}"] = pd.Series(grid.ravel(), index=index).round().astype("Int32")
    for key, grid in panel.weather.items():
        tenths = pd.Series(grid.ravel() * 10, index=index).round()
        columns["weather:" + ":".join(key)] = tenths.astype("Int16")
    table = pd.DataFrame(columns)
    table["load_published"] = panel.load_published.repeat(24)
    table["weather_published"] = panel.weather_published.repeat(24)
    return table.reset_index()


def _weather_key(column: str) -> tuple[str, str, str]:
    _, model, variable, zone = column.split(":")
    return model, variable, zone


def from_table(table: pd.DataFrame) -> Panel:
    days = list(table["day"].iloc[::24])
    if days != date_range(days[0], days[-1] + timedelta(days=1)):
        raise ValueError("panel table has missing or unsorted days")

    def grid(column: str, scale: float) -> np.ndarray:
        return (table[column].to_numpy(dtype=float, na_value=np.nan) / scale).reshape(-1, 24)

    weather_keys = [c for c in table.columns if c.startswith("weather:")]
    return Panel(
        days=days,
        load={c.split(":")[1]: grid(c, 1) for c in table.columns if c.startswith("load:")},
        load_published=pd.DatetimeIndex(table["load_published"].iloc[::24]),
        weather={_weather_key(c): grid(c, 10) for c in weather_keys},
        weather_published=pd.DatetimeIndex(table["weather_published"].iloc[::24]),
    )


def _append(a: pd.DatetimeIndex, b: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([*a, *b])


def join(first: Panel, second: Panel) -> Panel:
    """Two panels that meet end to start, as one."""
    if second.days[0] != first.days[-1] + timedelta(days=1):
        raise ValueError(f"panels do not meet: {first.days[-1]} then {second.days[0]}")
    return Panel(
        days=first.days + second.days,
        load={k: np.concatenate([v, second.load[k]]) for k, v in first.load.items()},
        load_published=_append(first.load_published, second.load_published),
        weather={k: np.concatenate([v, second.weather[k]]) for k, v in first.weather.items()},
        weather_published=_append(first.weather_published, second.weather_published),
    )


def lag(values: np.ndarray, days: int) -> np.ndarray:
    """The array as it stood `days` earlier; the first rows become missing."""
    out = np.full_like(values, np.nan)
    if days < len(values):
        out[days:] = values[: len(values) - days]
    return out


def lag_times(times: pd.DatetimeIndex, days: int) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.Series(times).shift(days))


def mean_of_lags(values: np.ndarray, first: int, last: int) -> np.ndarray:
    """Mean over lags first..last, ignoring missing days."""
    stack = np.stack([lag(values, k) for k in range(first, last + 1)])
    present = ~np.isnan(stack)
    count = present.sum(axis=0)
    total = np.where(present, stack, 0).sum(axis=0)
    out: np.ndarray = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    return out


def trailing_mean(values: np.ndarray, hours: int) -> np.ndarray:
    """Mean of the last `hours` hours ending with each cell, running across midnight."""
    flat = pd.Series(values.reshape(-1))
    mean = flat.rolling(hours, min_periods=max(1, hours // 2)).mean()
    return mean.to_numpy().reshape(values.shape)


def shift_hours(values: np.ndarray, hours: int) -> np.ndarray:
    return pd.Series(values.reshape(-1)).shift(hours).to_numpy().reshape(values.shape)
