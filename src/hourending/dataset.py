"""Turn raw downloads into tidy tables.

load.parquet           operational load in MW by zone, indexed by UTC hour-ending
load_source.parquet    which source each system hour came from
native.parquet         ERCOT's settled native load, for the sensitivity check
operator.parquet       ERCOT's day-ahead forecast, its reported demand, and fuel mix
zone_operator.parquet  ERCOT's zone forecasts and candidate models, 2022 onward
weather.parquet        station forecasts by run and valid time, morning runs only

Which load? ERCOT publishes three hourly histories that disagree by up to 900 MW. Its day-ahead
forecast aims at *operational* load, the zone actuals it posts every morning (NP6-345-CD), and
those are exactly what it files with EIA-930 by sub-region. Scoring its forecast against settled
native load instead would hand us a 640 MW head start in 2025. So operational load is the target
for training and scoring alike, and older data is spliced on only for training. See docs/DATA.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Final

import numpy as np
import pandas as pd

from hourending import clock, paths
from hourending.sources import eia930, ercot_history, ercot_metrics, mos
from hourending.zones import SERIES, SYSTEM, ZONES

#: ERCOT posts yesterday's zone actuals (NP6-345-CD) at about this Central time.
LOAD_PUBLISHED: Final = time(6, 0)

#: Rotating outages held load below demand from 15 to 18 February 2021, with the approach and the
#: recovery distorted on both sides. These days teach a model the wrong lesson and score it on
#: something nobody forecasts, so they are masked everywhere except the Uri case study.
URI_FIRST: Final = date(2021, 2, 14)
URI_LAST: Final = date(2021, 2, 20)

#: The issue job starts near 17:30 UTC, so the 18Z cycle is off limits even on winter days when
#: it would technically be out before 14:30 Central.
LAST_RUN_HOUR: Final = 13


@dataclass(frozen=True)
class Tables:
    load: pd.DataFrame
    operator: pd.DataFrame
    weather: pd.DataFrame


def is_uri(days: pd.Index) -> np.ndarray:
    return np.asarray([URI_FIRST <= d <= URI_LAST for d in days], dtype=bool)


def load_published(day: date) -> pd.Timestamp:
    """When the actual load of a Central day became public."""
    local = datetime.combine(day + timedelta(days=1), LOAD_PUBLISHED, tzinfo=clock.CENTRAL)
    return pd.Timestamp(local).tz_convert("UTC")


def check_hours(table: pd.DataFrame) -> None:
    index = pd.DatetimeIndex(table.index)
    if not index.equals(pd.date_range(index[0], index[-1], freq="h")):
        raise ValueError("missing, repeated or unsorted hours")


def check_load(load: pd.DataFrame) -> None:
    """Fail on anything that would mean the hours or the units were misread."""
    check_hours(load)
    if int(load[SYSTEM].isna().sum()) > 48:
        raise ValueError("too many missing system hours")
    if not load[SYSTEM].dropna().between(18_000, 130_000).all():
        raise ValueError("system load outside 18 to 130 GW")
    gap = (load[list(ZONES)].sum(axis=1, min_count=8) - load[SYSTEM]).abs()
    if float((gap > 5).mean()) > 0.001:
        raise ValueError("zones do not add up to the system")


def build_native(raw: Path) -> pd.DataFrame:
    native = pd.concat([ercot_history.read(p) for p in sorted((raw / "native_load").iterdir())])
    check_load(native)
    return native


def build_operator(raw: Path) -> pd.DataFrame:
    table = pd.concat([eia930.read_balance(p) for p in _csvs(raw, "BALANCE")])
    if not table.index.is_unique:
        raise ValueError("EIA-930 repeats hours")
    return table


def build_subregion(raw: Path) -> pd.DataFrame:
    """Operational load by zone as ERCOT files it, with impossible values removed.

    An hour counts only if all eight zones are present and none has jumped to less than half or
    more than double the same hour a day either side.
    """
    table: pd.DataFrame = pd.concat([eia930.read_subregion(p) for p in _csvs(raw, "SUBREGION")])
    table = table.reindex(pd.date_range(table.index[0], table.index[-1], freq="h"))[list(ZONES)]
    nearby = pd.concat([table.shift(24), table.shift(-24)]).groupby(level=0).mean()
    plausible = (table > 0.5 * nearby) & (table < 2 * nearby) | nearby.isna()
    table[~(plausible & (table > 0))] = np.nan
    table[table.isna().any(axis=1)] = np.nan
    return table


def _csvs(raw: Path, kind: str) -> list[Path]:
    return sorted((raw / "eia930").glob(f"{kind}_*.csv"))


def splice(
    native: pd.DataFrame,
    subregion: pd.DataFrame,
    metrics: pd.DataFrame,
    demand: pd.Series,
) -> tuple[pd.DataFrame, pd.Series]:
    """Operational load for every hour, and the source of each.

    Order of preference: the sub-region filing, then the same actuals as printed in ERCOT's metrics
    workbooks, then earlier series used for training only. Before sub-regions were filed the system
    comes from EIA's demand column (within 50 MW of operational load in every year they overlap up
    to 2023) and the zones from native load scaled by 2019's average ratio between the two.
    """
    columns = list(SERIES)
    ops = subregion.assign(**{SYSTEM: subregion.sum(axis=1, min_count=8)})[columns]
    printed = metrics.pivot(index="hour", columns="zone", values="actual")[columns]
    printed = printed[(printed[list(ZONES)].sum(axis=1) - printed[SYSTEM]).abs() < 5]

    overlap = ops.dropna().loc[:"2019-12-31"].index.intersection(native.index)
    ratio = ops.loc[overlap].mean() / native.loc[overlap].mean()
    scaled = native[columns] * ratio
    scaled[SYSTEM] = demand.reindex(native.index).where(lambda s: s.between(18_000, 130_000))
    scaled[SYSTEM] = scaled[SYSTEM].fillna(native[SYSTEM])

    load = pd.DataFrame(index=native.index, columns=columns, dtype="float64")
    source = pd.Series("missing", index=native.index, name="source")
    for name, candidate in (("eia930", ops), ("ercot_metrics", printed), ("spliced", scaled)):
        rows = candidate.reindex(native.index).dropna().index
        rows = rows[load.loc[rows, SYSTEM].isna()]
        load.loc[rows] = candidate.loc[rows]
        source.loc[rows] = name
    return load, source


def morning_runs(forecasts: pd.DataFrame) -> pd.DataFrame:
    """Keep runs the issue job could have used, out to the end of the following Central day."""
    lead = forecasts["valid"] - forecasts["run"]
    keep = (forecasts["run"].dt.hour <= LAST_RUN_HOUR) & (lead <= pd.Timedelta(hours=54))
    morning: pd.DataFrame = forecasts.loc[keep]
    return morning


def build_weather(raw: Path) -> pd.DataFrame:
    parts = [morning_runs(mos.read(p)) for p in sorted((raw / "mos").glob("*/*.csv.gz"))]
    table = pd.concat(parts, ignore_index=True)
    table = table.drop_duplicates(["model", "station", "run", "valid"], keep="last")
    for column in ("station", "model"):
        table[column] = table[column].astype("category")
    for column in ("tmp", "dpt", "wsp", "sky"):
        table[column] = table[column].astype("float32")
    return table.sort_values(["model", "station", "run", "valid"], ignore_index=True)


def build_zone_operator(raw: Path) -> pd.DataFrame:
    """ERCOT's own zone forecasts and candidate models, 2022 onward."""
    files = sorted((raw / "mtlf_metrics").glob("*.xlsx"))
    return pd.concat([ercot_metrics.read(p, p.stem) for p in files], ignore_index=True)


def build() -> None:
    out = paths.PROCESSED
    out.mkdir(parents=True, exist_ok=True)
    native = build_native(paths.RAW)
    operator = build_operator(paths.RAW)
    zone_operator = build_zone_operator(paths.RAW)
    load, source = splice(
        native, build_subregion(paths.RAW), zone_operator, operator["demand_adjusted"]
    )
    check_hours(load)
    native.to_parquet(out / "native.parquet")
    load.to_parquet(out / "load.parquet")
    source.to_frame().to_parquet(out / "load_source.parquet")
    operator.to_parquet(out / "operator.parquet")
    zone_operator.to_parquet(out / "zone_operator.parquet")
    build_weather(paths.RAW).to_parquet(out / "weather.parquet")


def read(folder: Path = paths.PROCESSED) -> Tables:
    return Tables(
        load=pd.read_parquet(folder / "load.parquet"),
        operator=pd.read_parquet(folder / "operator.parquet"),
        weather=pd.read_parquet(folder / "weather.parquet"),
    )
