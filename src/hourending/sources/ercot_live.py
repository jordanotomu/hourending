"""ERCOT's public report list (MIS): the last few days of actuals and forecasts, as published.

Each document carries its publication time, so the live record can prove which of ERCOT's hourly
forecast issues it is being compared with.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import date
from typing import Final

import httpx
import pandas as pd

from hourending import clock
from hourending.fetch import Pacer, SourceError, get
from hourending.zones import ALIASES, canonical

LIST_URL: Final = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS?reportTypeId="
FILE_URL: Final = "https://www.ercot.com/misdownload/servlets/mirDownload?doclookupId="

#: Report type ids.
ACTUAL_BY_ZONE: Final = 13101  # NP6-345-CD, daily at about 05:50 Central for the day before
FORECAST_BY_ZONE: Final = 12312  # NP3-561-CD, every hour at half past


@dataclass(frozen=True)
class Document:
    id: str
    name: str
    published: pd.Timestamp


def parse_list(body: bytes) -> list[Document]:
    """CSV documents, newest first."""
    try:
        listing = json.loads(body)["ListDocsByRptTypeRes"]["DocumentList"]
        docs = [item["Document"] for item in listing]
        out = [
            Document(
                id=str(d["DocID"]),
                name=str(d["ConstructedName"]),
                published=pd.Timestamp(d["PublishDate"]).tz_convert("UTC"),
            )
            for d in docs
            if str(d["FriendlyName"]).lower().endswith("csv")
        ]
    except (ValueError, KeyError, TypeError) as exc:
        raise SourceError(f"ERCOT report list not understood: {exc}") from exc
    if not out:
        raise SourceError("ERCOT report list is empty")
    return sorted(out, key=lambda d: d.published, reverse=True)


def documents(http: httpx.Client, report: int, pacer: Pacer | None = None) -> list[Document]:
    return parse_list(get(http, f"{LIST_URL}{report}", pacer, attempts=3).content)


def parse_table(body: bytes) -> pd.DataFrame:
    """Zone table indexed by UTC hour-ending, from either the actuals or the forecast report."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            frame = pd.read_csv(io.BytesIO(archive.read(archive.namelist()[0])))
    except (zipfile.BadZipFile, IndexError, pd.errors.ParserError) as exc:
        raise SourceError(f"ERCOT report is not a zipped table: {exc}") from exc
    day_column, hour_column = frame.columns[:2]
    parts = []
    for label, rows in frame.groupby(day_column, sort=False):
        day: date = pd.to_datetime(str(label), format="%m/%d/%Y").date()
        numbers = [int(str(h).split(":")[0]) for h in rows[hour_column]]
        zones = {c: canonical(c) for c in frame.columns[2:] if c.upper() in ALIASES}
        table = rows[list(zones)].rename(columns=zones).astype("float64")
        table.index = clock.to_utc(day, numbers).rename("hour")
        parts.append(table)
    return pd.concat(parts).sort_index()


def fetch_table(http: httpx.Client, doc: Document, pacer: Pacer | None = None) -> pd.DataFrame:
    return parse_table(get(http, f"{FILE_URL}{doc.id}", pacer, attempts=3).content)
