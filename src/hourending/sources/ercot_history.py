"""ERCOT's hourly native load by weather zone, one workbook a year."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Final

import numpy as np
import pandas as pd

from hourending import clock
from hourending.fetch import Pacer, Store
from hourending.zones import ALIASES, SERIES, canonical

_DOCS: Final = "https://www.ercot.com/files/docs"
URLS: Final[dict[int, str]] = {
    2012: f"{_DOCS}/2015/10/22/2012_ercot_hourly_load_data.xls",
    2013: f"{_DOCS}/2015/10/22/2013_ercot_hourly_load_data.xls",
    2014: f"{_DOCS}/2015/10/22/2014_ercot_hourly_load_data.xls",
    2015: f"{_DOCS}/2016/01/07/native_load_2015.xls",
    2016: f"{_DOCS}/2017/01/10/native_Load_2016.zip",
    2017: f"{_DOCS}/2018/01/09/native_load_2017.zip",
    2018: f"{_DOCS}/2019/01/07/native_load_2018.zip",
    2019: f"{_DOCS}/2020/01/09/Native_Load_2019.zip",
    2020: f"{_DOCS}/2021/01/12/Native_Load_2020.zip",
    2021: f"{_DOCS}/2021/11/12/Native_Load_2021.zip",
    2022: f"{_DOCS}/2022/02/08/Native_Load_2022.zip",
    2023: f"{_DOCS}/2023/02/09/Native_Load_2023.zip",
    2024: f"{_DOCS}/2024/02/06/Native_Load_2024.zip",
    2025: f"{_DOCS}/2025/02/11/Native_Load_2025.zip",
    2026: f"{_DOCS}/2026/02/10/Native_Load_2026.zip",
}


def download(store: Store) -> dict[int, Path]:
    pacer = Pacer(1.5)
    return {
        year: store.fetch(f"native_load/{year}{Path(url).suffix}", url, pacer)
        for year, url in URLS.items()
    }


def _workbook(path: Path) -> pd.DataFrame:
    body = path.read_bytes()
    if path.suffix == ".zip":
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            names = [n for n in archive.namelist() if re.search(r"\.xlsx?$", n, re.I)]
            if len(names) != 1:
                raise ValueError(f"{path.name}: expected one workbook, found {names}")
            body = archive.read(names[0])
    return pd.read_excel(io.BytesIO(body), engine="calamine")


_LABEL = re.compile(r"^(\d\d/\d\d/\d{4}) (\d\d):00( DST)?$")


def _hour_number(label: object) -> tuple[date, int]:
    """(calendar day, hour-ending 1..24) from either label style ERCOT has used."""
    if isinstance(label, str):
        match = _LABEL.match(label.strip())
        if not match:
            raise ValueError(f"unreadable hour label {label!r}")
        return pd.Timestamp(match[1]).date(), int(match[2])
    # Older workbooks store a spreadsheet date that is a few milliseconds off the hour, and write
    # midnight as 00:00 of the following day.
    if not isinstance(label, datetime):
        raise ValueError(f"unreadable hour label {label!r}")
    stamp = pd.Timestamp(label).round("h")
    if stamp.hour == 0:
        return (stamp - pd.Timedelta(days=1)).date(), 24
    return stamp.date(), stamp.hour


def parse(sheet: pd.DataFrame) -> pd.DataFrame:
    """Zone loads in MW indexed by UTC hour-ending."""
    labels = [_hour_number(v) for v in sheet.iloc[:, 0]]
    columns = {c: canonical(str(c)) for c in sheet.columns[1:] if str(c).strip().upper() in ALIASES}
    if sorted(columns.values()) != sorted(SERIES):
        raise ValueError(f"unexpected load columns {list(sheet.columns)}")

    by_day: dict[date, list[int]] = {}
    for day, hour in labels:
        by_day.setdefault(day, []).append(hour)
    days = sorted(by_day)
    if [d for d, _ in labels] != [d for d in days for _ in by_day[d]]:
        raise ValueError("rows are not in date order")
    index = pd.DatetimeIndex(np.concatenate([clock.to_utc(d, by_day[d]) for d in days]), tz="UTC")

    out = sheet.rename(columns=columns)[list(SERIES)].astype("float64")
    out.index = index.rename("hour")
    return out


def read(path: Path) -> pd.DataFrame:
    return parse(_workbook(path))
