"""ERCOT's monthly mid-term load forecast metrics: for 2022 onward, the forecast ERCOT selected and
every candidate model it chose between, hour by hour for each weather zone.

Used for zone-level comparison only. The system comparison uses EIA-930, which covers more years.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Final

import pandas as pd

from hourending import clock
from hourending.fetch import Pacer, Store
from hourending.zones import canonical

_DOCS: Final = "https://www.ercot.com/files/docs"
_MTLF: Final = "Mid_Term_Load_Forecast_Metrics"
URLS: Final[dict[str, str]] = {
    "2022-02": f"{_DOCS}/2022/03/11/{_MTLF}_February_2022.xlsx",
    "2022-03": f"{_DOCS}/2022/04/20/{_MTLF}_March_2022.xlsx",
    "2022-04": f"{_DOCS}/2022/06/16/{_MTLF}_April_2022.xlsx",
    "2022-05": f"{_DOCS}/2022/06/16/{_MTLF}_May_2022.xlsx",
    "2022-06": f"{_DOCS}/2022/07/29/{_MTLF}_June_2022.xlsx",
    "2022-07": f"{_DOCS}/2024/01/24/{_MTLF}_Jul_2022.xlsx",
    "2022-08": f"{_DOCS}/2022/09/23/{_MTLF}_Aug_2022.xlsx",
    "2022-09": f"{_DOCS}/2022/10/21/{_MTLF}_Sep_2022.xlsx",
    "2022-10": f"{_DOCS}/2022/11/30/{_MTLF}_Oct_2022.xlsx",
    "2022-11": f"{_DOCS}/2023/01/13/{_MTLF}_Nov_2022.xlsx",
    "2022-12": f"{_DOCS}/2023/01/13/Mid-Term-Load-Forecast-Metrics-Dec-2022.xlsx",
    "2023-01": f"{_DOCS}/2023/02/15/{_MTLF}_Jan_2023.xlsx",
    "2023-02": f"{_DOCS}/2023/03/29/Mid-Term-Load-Forecast-Metrics-Feb-2023.xlsx",
    "2023-03": f"{_DOCS}/2023/04/26/{_MTLF}_Mar_2023.xlsx",
    "2023-04": f"{_DOCS}/2023/06/23/{_MTLF}_Apr_2023.xlsx",
    "2023-05": f"{_DOCS}/2023/06/21/{_MTLF}_May_2023.xlsx",
    "2023-06": f"{_DOCS}/2023/07/14/{_MTLF}_Jun_2023.xlsx",
    "2023-07": f"{_DOCS}/2023/08/21/{_MTLF}_July_2023.xlsx",
    "2023-08": f"{_DOCS}/2023/10/20/{_MTLF}_Aug_2023.xlsx",
    "2023-09": f"{_DOCS}/2023/10/20/{_MTLF}_Sep_2023.xlsx",
    "2023-10": f"{_DOCS}/2023/11/29/{_MTLF}_Oct_2023.xlsx",
    "2023-11": f"{_DOCS}/2024/01/24/{_MTLF}_Nov_2023.xlsx",
    "2023-12": f"{_DOCS}/2024/02/02/{_MTLF}_Dec_2023.xlsb.xlsx",
    "2024-01": f"{_DOCS}/2024/02/20/{_MTLF}_Jan_2024.xlsb.xlsx",
    "2024-02": f"{_DOCS}/2024/03/08/{_MTLF}_Feb_2024.xlsb.xlsx",
    "2024-03": f"{_DOCS}/2024/04/03/{_MTLF}_Mar_2024.xlsb.xlsx",
    "2024-04": f"{_DOCS}/2024/05/02/{_MTLF}_Apr_2024.xlsb.xlsx",
    "2024-05": f"{_DOCS}/2024/06/19/{_MTLF}_May_2024.xlsx",
    "2024-06": f"{_DOCS}/2024/07/01/{_MTLF}_June_2024.xlsx",
    "2024-07": f"{_DOCS}/2024/08/08/{_MTLF}_July_2024.xlsx",
    "2024-08": f"{_DOCS}/2024/09/06/{_MTLF}_Aug_2024.xlsx",
    "2024-09": f"{_DOCS}/2024/10/07/{_MTLF}_Sep_2024.xlsx",
    "2024-10": f"{_DOCS}/2024/11/14/{_MTLF}_Oct_2024.xlsb.xlsx",
    "2024-11": f"{_DOCS}/2024/12/05/mid_term_load_forecast_metrics_nov_2024-xlsb.xlsx",
    "2024-12": f"{_DOCS}/2025/01/07/{_MTLF}_Dec_2024.xlsb.xlsx",
    "2025-01": f"{_DOCS}/2025/02/04/mid_term_load_forecast_metrics_jan_2025-xlsb.xlsx",
    "2025-02": f"{_DOCS}/2025/03/21/{_MTLF}_Feb_2025.xlsb.xlsx",
    "2025-03": f"{_DOCS}/2025/04/07/{_MTLF}_Mar_2025.xlsb.xlsx",
    "2025-04": f"{_DOCS}/2025/05/05/{_MTLF}.xlsb.xlsx",
    "2025-05": f"{_DOCS}/2025/06/12/{_MTLF}_May_2025.xlsb.xlsx",
    "2025-06": f"{_DOCS}/2025/08/06/{_MTLF}_June_2025.xlsx",
    "2025-07": f"{_DOCS}/2025/08/06/{_MTLF}_July_2025.xlsx",
    "2025-08": f"{_DOCS}/2025/09/08/{_MTLF}_Aug_2025.xlsx",
    "2025-09": f"{_DOCS}/2025/10/03/{_MTLF}_Sep_2025.xlsx",
    "2025-10": f"{_DOCS}/2025/11/05/{_MTLF}_Oct_2025.xlsx",
    "2025-11": f"{_DOCS}/2025/12/03/{_MTLF}_Nov_2025.xlsx",
    "2026-01": f"{_DOCS}/2026/03/27/MidTerm_Load_Metrics_Jan26.xlsx",
    "2026-02": f"{_DOCS}/2026/03/27/MidTerm_Load_Metrics_Feb26.xlsx",
}


def download(store: Store) -> dict[str, Path]:
    pacer = Pacer(1.5)
    return {
        month: store.fetch(f"mtlf_metrics/{month}.xlsx", url, pacer) for month, url in URLS.items()
    }


_STAMP: Final = re.compile(r"^(\d\d)([A-Z]{3})(\d{4}):(\d\d):00:00$")


def _instant(label: object) -> pd.Timestamp | None:
    """UTC hour-ending for a workbook label, or None on clock-change days.

    These workbooks write the changed hours three different ways across the years. Two days a year
    are not worth guessing at, so they are left out of the zone comparison.
    """
    text = str(label).strip()
    match = _STAMP.match(text)
    if match:
        day = pd.to_datetime(f"{match[1]}{match[2]}{match[3]}", format="%d%b%Y")
        hour = int(match[4])
    else:
        stamp, clock_text = text.split(" ")
        day = pd.to_datetime(stamp, format="%m/%d/%Y")
        hour = int(clock_text.split(":")[0])
    if hour == 0:
        day, hour = day - pd.Timedelta(days=1), 24
    hours = clock.day_hours(day.date())
    return hours[hour - 1] if len(hours) == 24 else None


def read(path: Path, month: str) -> pd.DataFrame:
    """Long table: hour, zone, actual, selected, and one column per candidate model."""
    sheets = pd.read_excel(io.BytesIO(path.read_bytes()), engine="calamine", sheet_name=None)
    parts = []
    for title, sheet in sheets.items():
        try:
            zone = canonical(str(title))
        except KeyError:
            continue
        table = sheet.rename(columns=lambda c: str(c).strip())
        stop = next(i for i, c in enumerate(table.columns) if c.startswith("Unnamed") or c == "")
        table = table.iloc[:, :stop].dropna(subset=[table.columns[0], "Actual"])
        values = table.iloc[:, 1:].apply(pd.to_numeric, errors="coerce").astype("float64")
        values.columns = [c.lower() for c in values.columns]
        values.insert(0, "zone", zone)
        values.insert(0, "hour", pd.DatetimeIndex([_instant(v) for v in table.iloc[:, 0]]))
        values = values.dropna(subset=["hour"])
        central = values["hour"].dt.tz_convert(clock.CENTRAL) - pd.Timedelta(hours=1)
        parts.append(values[central.dt.strftime("%Y-%m") == month])
    if not parts:
        raise ValueError(f"{path.name}: no zone sheets in {list(sheets)}")
    combined: pd.DataFrame = pd.concat(parts, ignore_index=True)
    return combined[~combined.duplicated(["hour", "zone"])]
