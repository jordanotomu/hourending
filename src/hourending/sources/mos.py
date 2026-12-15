"""National Weather Service station forecasts exactly as issued, from the Iowa Environmental
Mesonet archive: GFS MOS (four runs a day) and the National Blend of Models short-range text.

This is the one place the project could most easily cheat. Archives of "historical forecasts" are
often stitched from the first hours of each run, which makes them close to observations. These are
the bulletins themselves, keyed by run time, so a forecast made at 12Z yesterday stays a forecast.
"""

from __future__ import annotations

import gzip
import io
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Final
from urllib.parse import urlencode

import pandas as pd

from hourending.fetch import Pacer, Store

BASE: Final = "https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py"
FIRST_YEAR: Final = {"GFS": 2013, "NBS": 2018}

#: How long after the nominal run time each bulletin is assumed to be public. GFS MOS goes out
#: about four hours after the run; the blend about one. Both are rounded up. See docs/LEAKAGE.md.
PUBLICATION_LAG: Final = {
    "GFS": pd.Timedelta(hours=4, minutes=30),
    "NBS": pd.Timedelta(hours=2),
}

#: Opaque cloud amount, in percent, for the sky categories GFS MOS reports.
CLOUD_PERCENT: Final = {"CL": 0.0, "FW": 20.0, "SC": 40.0, "BK": 75.0, "OV": 100.0}

#: The archive answers 429 to anything much faster than this.
PACE_SECONDS: Final = 4.0


def url(station: str, model: str, start: str, stop: str) -> str:
    query = {"station": station, "model": model, "sts": start, "ets": stop, "format": "csv"}
    return f"{BASE}?{urlencode(query)}"


def jobs(stations: tuple[str, ...], end: date) -> Iterator[tuple[str, str]]:
    """(name, url) for each station, model and calendar year up to `end` (exclusive)."""
    for model, first in FIRST_YEAR.items():
        for station in stations:
            for year in range(first, end.year + 1):
                stop = min(date(year + 1, 1, 1), end)
                yield (
                    f"mos/{model}/{station}_{year}.csv.gz",
                    url(station, model, f"{year}-01-01T00:00Z", f"{stop}T00:00Z"),
                )


def check_csv(body: bytes) -> bytes:
    if not body.startswith(b"runtime,ftime,model"):
        raise ValueError(f"not a MOS table: {body[:80]!r}")
    return body


def _pack(body: bytes) -> bytes:
    return gzip.compress(check_csv(body), mtime=0)


def download(store: Store, stations: tuple[str, ...], end: date) -> list[Path]:
    pacer = Pacer(PACE_SECONDS)
    return [store.fetch(name, u, pacer, _pack) for name, u in jobs(stations, end)]


def parse(body: bytes) -> pd.DataFrame:
    """One row per station, run and valid time, in consistent units, with the publication time."""
    frame = pd.read_csv(io.BytesIO(body), low_memory=False)
    out = pd.DataFrame(
        {
            "station": frame["station"].astype(str),
            "model": frame["model"].astype(str),
            "run": pd.to_datetime(frame["runtime"], utc=True),
            "valid": pd.to_datetime(frame["ftime"], utc=True),
            "tmp": pd.to_numeric(frame["tmp"], errors="coerce"),
            "dpt": pd.to_numeric(frame["dpt"], errors="coerce"),
            "wsp": pd.to_numeric(frame["wsp"], errors="coerce"),
        }
    )
    if "sky" in frame and (out["model"] == "NBS").all():
        out["sky"] = pd.to_numeric(frame["sky"], errors="coerce")
    elif "cld" in frame:
        out["sky"] = frame["cld"].astype("string").str.strip().map(CLOUD_PERCENT)
    else:
        out["sky"] = float("nan")
    out["sky"] = out["sky"].astype("float64")
    # 999 and 99 are the bulletins' missing codes; anything else outside these ranges is corrupt.
    out["tmp"] = out["tmp"].where(out["tmp"].between(-40, 130))
    out["dpt"] = out["dpt"].where(out["dpt"].between(-60, 95))
    out["wsp"] = out["wsp"].where(out["wsp"].between(0, 90))
    out["sky"] = out["sky"].where(out["sky"].between(0, 100))
    out["published"] = out["run"] + out["model"].map(PUBLICATION_LAG)
    return out.dropna(subset=["tmp"])


def read(path: Path) -> pd.DataFrame:
    return parse(gzip.decompress(path.read_bytes()))
