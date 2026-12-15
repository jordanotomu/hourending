import gzip
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from hourending import clock, holidays
from hourending.fetch import SourceError
from hourending.sources import eia930, ercot_history, ercot_live, ghcnh, mos
from hourending.zones import SERIES, ZONES


def _sheet(labels: list[object]) -> pd.DataFrame:
    data: dict[str, list[object]] = {"Hour Ending": labels}
    for i, name in enumerate(
        ["COAST", "EAST", "FWEST", "NORTH", "NCENT", "SOUTH", "SCENT", "WEST"], start=1
    ):
        data[name] = [float(i * 100 + h) for h in range(len(labels))]
    sheet = pd.DataFrame(data)
    sheet["ERCOT"] = sheet.iloc[:, 1:].sum(axis=1)
    return sheet


def test_native_load_text_labels_with_repeated_hour() -> None:
    labels: list[object] = ["11/03/2024 01:00", "11/03/2024 02:00", "11/03/2024 02:00 DST"]
    labels += [f"11/03/2024 {h:02d}:00" for h in range(3, 25)]
    table = ercot_history.parse(_sheet(labels))
    assert table.index.equals(clock.day_hours(date(2024, 11, 3)).rename("hour"))
    assert list(table.columns) == list(SERIES)
    assert table["SOUTH"].iloc[0] == 600


def test_native_load_drifting_spreadsheet_dates() -> None:
    hours = pd.date_range("2016-01-01 01:00", periods=24, freq="h")
    labels: list[object] = [t - pd.Timedelta(milliseconds=3) for t in hours]
    table = ercot_history.parse(_sheet(labels))
    assert table.index.equals(clock.day_hours(date(2016, 1, 1)).rename("hour"))


def test_native_load_refuses_a_missing_hour() -> None:
    labels: list[object] = [f"01/10/2024 {h:02d}:00" for h in range(1, 24)]
    with pytest.raises(ValueError, match="expected 24 hours"):
        ercot_history.parse(_sheet(labels))


def test_mos_rows_know_when_they_were_published() -> None:
    body = (
        b"runtime,ftime,model,tmp,dpt,cld,wsp,station\n"
        b"2021-02-14 12:00:00,2021-02-15 12:00:00,GFS,9,2,OV,12,KDFW\n"
        b"2021-02-14 12:00:00,2021-02-15 15:00:00,GFS,999,2,CL,99,KDFW\n"
    )
    table = mos.parse(body)
    assert len(table) == 1, "a row without a temperature is dropped"
    row = table.iloc[0]
    assert row["published"] == pd.Timestamp("2021-02-14 16:30", tz="UTC")
    assert (row["tmp"], row["sky"], row["wsp"]) == (9, 100, 12)


def test_mos_rejects_an_error_page() -> None:
    with pytest.raises(ValueError, match="not a MOS table"):
        mos.check_csv(b"Too many requests from your IP address, slow down.")


def test_eia_series_response() -> None:
    body = json.dumps(
        [
            {
                "data": [
                    {
                        "TYPE_ID": kind,
                        "VALUES": {
                            "DATES": ["12/14/2026 00:00:00", "12/14/2026 01:00:00"],
                            "DATA": [value, None],
                        },
                    }
                    for kind, value in (("D", 55810), ("DF", 56000))
                ]
            }
        ]
    ).encode()
    table = eia930.parse_series(
        body, "TYPE_ID", lambda kind: {"D": "demand", "DF": "forecast"}[kind]
    )
    assert table.index[0] == pd.Timestamp("2026-12-14 00:00", tz="UTC")
    assert table["demand"].iloc[0] == 55810
    assert table["forecast"].isna().tolist() == [False, True]
    with pytest.raises(SourceError):
        eia930.parse_series(b"<html>maintenance</html>", "TYPE_ID", str)


def test_live_report_columns_are_matched_by_name_not_position() -> None:
    """The actuals put Southern before South Central; the forecasts do the opposite."""
    header = (
        "OperDay,HourEnding,COAST,EAST,FAR_WEST,NORTH,NORTH_C,SOUTHERN,SOUTH_C,WEST,TOTAL,DSTFlag"
    )
    rows = [f"12/14/2026,{h:02d}:00,1,2,3,4,5,6,7,8,36,N" for h in range(1, 25)]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("report.csv", "\n".join([header, *rows]))
    table = ercot_live.parse_table(buffer.getvalue())
    assert table.iloc[0].to_dict() == {
        "COAST": 1, "EAST": 2, "FWEST": 3, "NORTH": 4, "NCENT": 5,
        "SOUTH": 6, "SCENT": 7, "WEST": 8, "ERCOT": 36,
    }  # fmt: skip
    assert set(ZONES) < set(table.columns)


@pytest.mark.parametrize(
    ("day", "name"),
    [
        (date(2021, 4, 2), "good_friday"),
        (date(2024, 5, 27), "memorial"),
        (date(2026, 11, 26), "thanksgiving"),
        (date(2025, 9, 1), "labor"),
        (date(2022, 1, 17), "mlk"),
    ],
)
def test_holidays(day: date, name: str) -> None:
    assert holidays.name(day) == name


def test_observed_holidays() -> None:
    assert holidays.observed(date(2021, 7, 5))
    assert holidays.observed(date(2026, 7, 3))
    assert not holidays.observed(date(2024, 7, 5))


def test_observations_are_converted_and_filed_under_the_nearest_hour(tmp_path: Path) -> None:
    path = tmp_path / "KDFW_2021.csv.gz"
    body = (
        "DATE,temperature,dew_point_temperature,wind_speed\n"
        "2021-07-01T17:53:00,35.0,20.0,5.0\n"
        "2021-07-01T18:53:00,99.0,20.0,5.0\n"
    )
    path.write_bytes(gzip.compress(body.encode()))
    table = ghcnh.read(path)
    row = table.loc[pd.Timestamp("2021-07-01 18:00", tz="UTC")]
    assert row["tmp"] == pytest.approx(95)
    assert row["wsp"] == pytest.approx(9.72, abs=0.01)
    assert table["tmp"].isna().tolist() == [False, True], "99 C is not a temperature"
