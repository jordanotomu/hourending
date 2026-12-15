"""EIA-930: the hourly demand, day-ahead forecast and fuel mix ERCOT reports to the federal
government. It carries the only public archive of ERCOT's day-ahead forecast back to 2015, and is
the fallback when ERCOT's own servers refuse a request.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Final

import pandas as pd

from hourending.fetch import Pacer, SourceError, Store, get
from hourending.zones import canonical

FILES: Final = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles"
API: Final = "https://www.eia.gov/electricity/930-api"

_BALANCE: Final = {
    "UTC Time at End of Hour": "hour",
    "Demand Forecast (MW)": "forecast",
    "Demand (MW)": "demand",
    "Demand (MW) (Adjusted)": "demand_adjusted",
    "Net Generation (MW)": "generation",
    "Net Generation (MW) from Solar": "solar",
    "Net Generation (MW) from Wind": "wind",
    "Net Generation (MW) from Natural Gas": "gas",
    "Net Generation (MW) from Coal": "coal",
    "Net Generation (MW) from Nuclear": "nuclear",
}


def _halves(end: date) -> Iterator[tuple[int, str]]:
    for year in range(2015, end.year + 1):
        for half, first_month in (("Jan_Jun", 1), ("Jul_Dec", 7)):
            if (year, half) != (2015, "Jan_Jun") and date(year, first_month, 1) < end:
                yield year, half


def _erco_rows(body: bytes, end: date) -> bytes:
    """Keep ERCOT's rows up to the snapshot date; the rest of the country is 99% of the file."""
    if b"Balancing Authority" not in body[:200]:
        raise ValueError(f"not an EIA-930 file: {body[:80]!r}")
    frame = pd.read_csv(io.BytesIO(body), dtype=str, thousands=None, encoding="utf-8-sig")
    frame = frame[frame["Balancing Authority"] == "ERCO"]
    day = pd.to_datetime(frame["Data Date"], format="%m/%d/%Y")
    return frame[day < pd.Timestamp(end)].to_csv(index=False).encode()


def download(store: Store, end: date) -> list[Path]:
    pacer = Pacer(2)
    out = []
    for year, half in _halves(end):
        kinds = ["BALANCE"] + (["SUBREGION"] if (year, half) >= (2018, "Jul_Dec") else [])
        for kind in kinds:
            out.append(
                store.fetch(
                    f"eia930/{kind}_{year}_{half}.csv",
                    f"{FILES}/EIA930_{kind}_{year}_{half}.csv",
                    pacer,
                    lambda body: _erco_rows(body, end),
                )
            )
    return out


def _number(column: pd.Series) -> pd.Series:
    return pd.to_numeric(column.astype("string").str.replace(",", ""), errors="coerce").astype(
        "float64"
    )


def read_balance(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype=str)
    out = pd.DataFrame({new: frame.get(old) for old, new in _BALANCE.items()})
    out["hour"] = pd.to_datetime(out["hour"], format="%m/%d/%Y %I:%M:%S %p", utc=True)
    for column in out.columns.drop("hour"):
        out[column] = _number(out[column])
    return out.set_index("hour").sort_index()


def read_subregion(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype=str)
    out = pd.DataFrame(
        {
            "hour": pd.to_datetime(
                frame["UTC Time at End of Hour"], format="%m/%d/%Y %I:%M:%S %p", utc=True
            ),
            "zone": frame["Sub-Region"].map(canonical),
            "mw": _number(frame["Demand (MW)"]),
        }
    )
    return out.pivot(index="hour", columns="zone", values="mw").sort_index()


def recent_system(store: Store, start: datetime, stop: datetime) -> pd.DataFrame:
    """Recent demand and day-ahead forecast from the keyless service behind EIA's Grid Monitor."""
    query = (
        "type%5B0%5D=D&type%5B1%5D=DF&respondent%5B0%5D=ERCO"
        f"&start={start:%m%d%Y}%20{start:%H}%3A00%3A00&end={stop:%m%d%Y}%20{stop:%H}%3A00%3A00"
        "&frequency=hourly&timezone=UTC&limit=10000&offset=0"
    )
    body = get(store.http, f"{API}/region_data/series_data?{query}").content
    return parse_series(body)


def parse_series(body: bytes) -> pd.DataFrame:
    try:
        series = json.loads(body)[0]["data"]
        columns = {
            {"D": "demand", "DF": "forecast"}[item["TYPE_ID"]]: pd.Series(
                item["VALUES"]["DATA"],
                index=pd.to_datetime(item["VALUES"]["DATES"], format="%m/%d/%Y %H:%M:%S", utc=True),
                dtype="float64",
            )
            for item in series
        }
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise SourceError(f"EIA series response not understood: {exc}") from exc
    frame = pd.DataFrame(columns).sort_index()
    frame.index.name = "hour"
    return frame
