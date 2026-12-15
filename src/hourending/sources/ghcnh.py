"""Observed station weather (NOAA GHCN hourly), for the perfect-weather ablation only.

Nothing in the forecasting path imports this module. It answers one question, how much of the
error is the weather forecast's fault, by rerunning the model with weather no one could have had.
"""

from __future__ import annotations

import gzip
import io
from datetime import date
from pathlib import Path
from typing import Final

import numpy as np
import pandas as pd

from hourending.fetch import Pacer, Store

BASE: Final = (
    "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year"
)
FIRST_YEAR: Final = 2017

IDS: Final[dict[str, str]] = {
    "KIAH": "USW00012960",
    "KHOU": "USW00012918",
    "KGLS": "USW00012923",
    "KVCT": "USW00012912",
    "KTYR": "USW00013972",
    "KLFK": "USW00093987",
    "KMAF": "USW00023023",
    "KINK": "USW00023040",
    "KSPS": "USW00013966",
    "KPRX": "USW00093955",
    "KDFW": "USW00003927",
    "KACT": "USW00013959",
    "KMWL": "USW00093985",
    "KCRP": "USW00012924",
    "KMFE": "USW00012959",
    "KLRD": "USW00012907",
    "KBRO": "USW00012919",
    "KAUS": "USW00013904",
    "KSAT": "USW00012921",
    "KABI": "USW00013962",
    "KSJT": "USW00023034",
    "KJCT": "USW00013973",
}

_COLUMNS: Final = ["DATE", "temperature", "dew_point_temperature", "wind_speed"]


def _pack(body: bytes) -> bytes:
    """Keep four of the file's 240 columns."""
    if not body.startswith(b"STATION|"):
        raise ValueError(f"not a GHCNh table: {body[:80]!r}")
    frame = pd.read_csv(io.BytesIO(body), sep="|", usecols=_COLUMNS, low_memory=False)
    return gzip.compress(frame[_COLUMNS].to_csv(index=False).encode(), mtime=0)


def download(store: Store, end: date) -> list[Path]:
    pacer = Pacer(1)
    return [
        store.fetch(
            f"ghcnh/{station}_{year}.csv.gz",
            f"{BASE}/{year}/psv/GHCNh_{id_}_{year}.psv",
            pacer,
            _pack,
        )
        for station, id_ in IDS.items()
        for year in range(FIRST_YEAR, end.year + 1)
    ]


def read(path: Path) -> pd.DataFrame:
    """Hourly observations in the units the bulletins use: Fahrenheit and knots."""
    raw = pd.read_csv(io.BytesIO(gzip.decompress(path.read_bytes())))
    at = pd.to_datetime(raw["DATE"], utc=True)
    table = pd.DataFrame(
        {
            "tmp": pd.to_numeric(raw["temperature"], errors="coerce") * 9 / 5 + 32,
            "dpt": pd.to_numeric(raw["dew_point_temperature"], errors="coerce") * 9 / 5 + 32,
            "wsp": pd.to_numeric(raw["wind_speed"], errors="coerce") * 1.943844,
        }
    )
    table = table.where((table["tmp"].between(-20, 125)) | table["tmp"].isna())
    # Reports cluster just before the hour, so each is filed under the nearest one.
    hourly: pd.DataFrame = table.groupby(at.dt.round("h")).mean()
    hourly.index = pd.DatetimeIndex(hourly.index, name="time")
    return hourly.replace([np.inf, -np.inf], np.nan)
