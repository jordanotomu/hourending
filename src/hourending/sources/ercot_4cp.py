"""ERCOT's Four Coincident Peak (4CP) reports: the official interval of each summer month's peak.

Each year ERCOT names the single 15-minute interval with the highest ERCOT demand in June, July,
August and September, from settlement data, and files the result with the PUC in late November.
The interval is printed in the column headers of the report ("July\\n7/22/2026 17:30"). The time is
the end of the interval, as in all of ERCOT's settlement data, so 17:30 means 17:15 to 17:30 and
falls in hour ending 18:00.

Where the reports live:
- 1996 to 2020: one archive under Key Documents on https://www.ercot.com/mktinfo/data_agg/4cp
- 2021 and 2022: the workbook attached to ERCOT's 4CP report filing at the PUC (projects 51878
  and 52933); ERCOT's report list no longer carries them
- 2023 on: ERCOT's public report list, report NP9-83-M (report type 13037)
"""

from __future__ import annotations

import io
import math
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Final

from python_calamine import CalamineWorkbook

from hourending.fetch import Pacer, Store

ARCHIVE: Final = (
    "https://www.ercot.com/files/docs/2022/01/13/1996-2020_FourCoincidentPeakCalculations.zip"
)
PUC: Final = "https://interchange.puc.texas.gov/Documents"
MIS: Final = "https://www.ercot.com/misdownload/servlets/mirDownload?doclookupId="
#: The 4CP workbook inside each PUC filing's attachment archive.
FILINGS: Final[dict[int, str]] = {
    2021: f"{PUC}/51878_52_1170904.ZIP",
    2022: f"{PUC}/52933_51_1255424.ZIP",
}
#: Document ids on ERCOT's report list (report type 13037), one final report a year.
REPORTS: Final[dict[int, str]] = {
    2023: "961277079",
    2024: "1055377059",
    2025: "1164129560",
    2026: "1304948690",
}
FIRST_YEAR: Final = 2015
MONTHS: Final = (6, 7, 8, 9)

_STAMP = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})")


@dataclass(frozen=True)
class Peak:
    """One month's 4CP interval, in Central prevailing time, labelled by its end."""

    month: str
    interval_end: datetime
    source: str

    @property
    def day(self) -> date:
        return self.interval_end.date()

    @property
    def hour_ending(self) -> int:
        """The hour-ending number (1 to 24) of the hour that contains the interval."""
        minutes = self.interval_end.hour * 60 + self.interval_end.minute
        return math.ceil(minutes / 60)


def _workbook_from_zip(pattern: str) -> Callable[[bytes], bytes]:
    def keep(body: bytes) -> bytes:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            names = [n for n in archive.namelist() if re.search(pattern, n, re.I)]
            if len(names) != 1:
                raise ValueError(f"expected one workbook matching {pattern}, found {names}")
            return archive.read(names[0])

    return keep


def download(store: Store) -> dict[int, Path]:
    pacer = Pacer(1.5)
    out: dict[int, Path] = {}
    archive = store.fetch("fourcp/1996-2020.zip", ARCHIVE, pacer)
    for year in range(FIRST_YEAR, 2021):
        out[year] = archive
    for year, url in FILINGS.items():
        keep = _workbook_from_zip(r"Four Coincident Peak Load Calculation\.xlsx$")
        out[year] = store.fetch(f"fourcp/{year}.xlsx", url, pacer, keep)
    for year, doc in REPORTS.items():
        out[year] = store.fetch(f"fourcp/{year}.xlsx", f"{MIS}{doc}", pacer)
    return out


def _book(path: Path, year: int) -> bytes:
    if path.suffix != ".zip":
        return path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        names = [
            n
            for n in archive.namelist()
            if f"/{year}/" in n and re.search(r"CoincidentPeakLoadCalculation\d{4}\.xlsx?$", n)
        ]
        if len(names) != 1:
            raise ValueError(f"{path.name}: expected one {year} workbook, found {names}")
        return archive.read(names[0])


def parse(body: bytes, year: int, source: str) -> list[Peak]:
    """The four intervals from the first header row of the report's first sheet."""
    book = CalamineWorkbook.from_filelike(io.BytesIO(body))
    rows = book.get_sheet_by_name(book.sheet_names[0]).to_python()
    for row in rows:
        stamps = [_STAMP.search(str(cell)) for cell in row]
        found = [m for m in stamps if m]
        if len(found) != 4:
            continue
        peaks = []
        for month, m in zip(MONTHS, found, strict=True):
            mo, dd, yy, hh, mi = (int(g) for g in m.groups())
            if (yy, mo) != (year, month):
                raise ValueError(f"{year} report: column for month {month} says {m.group(0)}")
            end = datetime(yy, mo, dd, hh, mi)  # noqa: DTZ001 - Central prevailing time
            peaks.append(Peak(f"{yy}-{mo:02d}", end, source))
        return peaks
    raise ValueError(f"{year} report: no header row with four interval times")


def source_of(year: int) -> str:
    if year in REPORTS:
        return f"ERCOT report NP9-83-M, document {REPORTS[year]}"
    if year in FILINGS:
        return f"ERCOT filing at the PUC, {FILINGS[year].rsplit('/', 1)[1]}"
    return "ERCOT 1996-2020 4CP archive"


def read(files: dict[int, Path]) -> list[Peak]:
    out = []
    for year in sorted(files):
        out.extend(parse(_book(files[year], year), year, source_of(year)))
    return out
