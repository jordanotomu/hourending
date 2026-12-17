"""4CP outlooks: deadline discipline, determinism, the daily step and the public feed."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from hourending import clock, export, fourcp, live, protocol
from hourending.sources.ercot_4cp import Peak
from hourending.zones import SYSTEM

SETTINGS = fourcp.Settings(trailing_days=7, analog_weeks=2, anchor=0.75, draws=2000)
DAY = date(2020, 7, 15)


def _peaks(first: date = date(2013, 1, 3), stop: date = date(2020, 10, 1)) -> pd.DataFrame:
    """Daily peaks with a summer hump, weekday dips and forecast errors of about 2%."""
    rng = np.random.default_rng(1)
    days = pd.Index([first + timedelta(days=i) for i in range((stop - first).days)], name="day")
    doy = np.array([d.timetuple().tm_yday for d in days])
    weekend = np.array([d.weekday() >= 5 for d in days])
    actual = 50_000 + 20_000 * np.exp(-(((doy - 210) / 45) ** 2)) - 3_000 * weekend
    actual = actual * np.exp(rng.normal(0, 0.03, len(days)))
    model = actual * np.exp(rng.normal(0, 0.02, len(days)))
    hour = np.full(len(days), 17.0)
    return pd.DataFrame(
        {
            "actual": actual.round(),
            "actual_he": hour,
            "model": model.round(),
            "model_he": hour,
            "ercot": (model * 1.01).round(),
            "ercot_he": hour,
        },
        index=days,
    )


def test_interval_end_maps_to_the_hour_that_contains_it() -> None:
    def he(hh: int, mm: int) -> int:
        return Peak("2024-07", datetime(2024, 7, 1, hh, mm), "test").hour_ending  # noqa: DTZ001

    assert (he(16, 45), he(17, 0), he(17, 15), he(17, 45)) == (17, 17, 18, 18)


def test_outlook_is_a_repeatable_probability() -> None:
    p = fourcp.Peaks(_peaks())
    a, b = fourcp.outlook(p, DAY, SETTINGS), fourcp.outlook(p, DAY, SETTINGS)
    assert a is not None
    assert a == b
    assert 0 <= a.probability <= 1
    assert a.days_left == 16
    assert a.hour_ending == 17
    assert a.month_max_day is not None
    assert a.month_max_day <= DAY - timedelta(days=2)


def test_nothing_after_the_deadline_moves_it() -> None:
    """Scramble every load from the day before onward and every later forecast: no change."""
    table = _peaks()
    p = fourcp.Peaks(table)
    scrambled = table.copy()
    after = scrambled.index >= DAY - timedelta(days=1)
    scrambled.loc[after, "actual"] *= 3
    scrambled.loc[scrambled.index > DAY, ["model", "ercot"]] *= 0.2
    assert fourcp.outlook(fourcp.Peaks(scrambled), DAY, SETTINGS) == fourcp.outlook(
        p, DAY, SETTINGS
    )


def test_the_newest_allowed_load_does_move_it() -> None:
    """Load from two days before is public at the deadline; a record there makes tomorrow lose."""
    table = _peaks()
    table.loc[DAY - timedelta(days=2), "actual"] = 1e6
    found = fourcp.outlook(fourcp.Peaks(table), DAY, SETTINGS)
    assert found is not None
    assert found.probability == 0
    assert found.month_max == 1e6


def test_a_towering_forecast_late_in_the_month_is_nearly_certain() -> None:
    table = _peaks()
    day = date(2020, 9, 29)
    table.loc[day, "model"] = 200_000
    found = fourcp.outlook(fourcp.Peaks(table), day, SETTINGS)
    assert found is not None
    assert found.probability > 0.99
    assert "above the month's highest" in found.reason()


def test_no_outlook_outside_the_season() -> None:
    assert fourcp.outlook(fourcp.Peaks(_peaks()), date(2020, 5, 20), SETTINGS) is None
    assert fourcp.next_season(date(2026, 12, 17)) == date(2027, 6, 1)
    assert fourcp.next_season(date(2027, 3, 1)) == date(2027, 6, 1)


def test_frozen_settings_round_trip_and_refuse_edits(tmp_path: Path) -> None:
    path = tmp_path / "4cp.json"
    fourcp.freeze(SETTINGS, path)
    assert fourcp.frozen(path) == SETTINGS
    path.write_text(path.read_text().replace('"anchor": 0.75', '"anchor": 1.0'))
    with pytest.raises(protocol.SealedError, match="fingerprint"):
        fourcp.frozen(path)


def test_scores_count_alerts_and_catches() -> None:
    p = fourcp.Peaks(_peaks())
    days = [d for d in fourcp.season_days((2019, 2020))]
    official = pd.DataFrame(
        {
            "day": [date(y, m, 20) for y in (2019, 2020) for m in (6, 7, 8, 9)],
            "hour_ending": 17,
        },
        index=pd.Index([f"{y}-{m:02d}" for y in (2019, 2020) for m in (6, 7, 8, 9)]),
    )
    table = fourcp.evaluate_days(p, official, days, replace(SETTINGS, draws=500))
    out = fourcp.summarise(table)
    assert out["days"] == 244
    assert out["peaks"] == 8
    every = out["thresholds"]["0.1"]
    assert every["of"] == 8
    assert 0 <= every["caught"] <= 8
    assert sum(r["days"] for r in out["reliability"]) == 244
    assert out["brier"]["climatology"] == pytest.approx(
        float(np.mean((table["climatology"] - table["is_4cp"]) ** 2)), abs=1e-5
    )


# --- The daily step and the feed -----------------------------------------------------------------


def _forecast(day: date, peak: float) -> dict[str, object]:
    hours = clock.day_hours(day)
    shape = np.linspace(0.7, 1.0, len(hours))
    bands = {name: [round(peak * v * k) for v in shape] for name, k in (
        ("p2_5", 0.94), ("p10", 0.97), ("p50", 1.0), ("p90", 1.03), ("p97_5", 1.06))}  # fmt: skip
    return {
        "day": str(day),
        "issued_at": f"{day - timedelta(days=1)}T17:20:00Z",
        "deadline": f"{day - timedelta(days=1)}T19:30:00Z",
        "late": False,
        "config": "test",
        "ercot_at_issue": None,
        "hours": [h.strftime("%Y-%m-%dT%H:%M:%SZ") for h in hours],
        "series": {SYSTEM: bands},
    }


def test_daily_step_writes_once_and_feeds_the_site(tmp_path: Path) -> None:
    base = _peaks(stop=date(2020, 7, 10))
    base.loc[base.index >= date(2020, 7, 1), "actual"] = 60_000.0
    ledger = live.Ledger(tmp_path / "live")
    for i, day in enumerate((date(2020, 7, 14), date(2020, 7, 15))):
        ledger.write("forecasts", day, _forecast(day, 70_000 + 500 * i))
    for day in (date(2020, 7, 10), date(2020, 7, 11), date(2020, 7, 12), date(2020, 7, 13)):
        hours = clock.day_hours(day)
        flat = pd.DataFrame({SYSTEM: np.full(len(hours), 65_000.0)}, index=hours)
        ledger.write("actuals", day, live.record(live.Table(flat, "test", None), day))
    now = pd.Timestamp("2020-07-14 12:20", tz="America/Chicago")
    made = fourcp.issue(ledger, DAY, now, base, SETTINGS)
    assert made is not None
    assert made["month_max"] == {"mw": 65000, "day": "2020-07-10"}
    before = ledger.path("fourcp", DAY).read_text()
    assert fourcp.issue(ledger, DAY, now + pd.Timedelta(hours=5), base, SETTINGS) is None
    assert ledger.path("fourcp", DAY).read_text() == before
    assert fourcp.issue(ledger, date(2020, 10, 2), now, base, SETTINGS) is None

    body = export.feed_day(ledger, DAY)
    assert body["fourcp"]["probability"] == made["probability"]
    assert body["hourEnding"] == list(range(1, 25))
    assert len(body["forecast"]["p97_5"]) == 24
    assert body["forecast"]["p10"][0] <= body["forecast"]["p50"][0] <= body["forecast"]["p90"][0]
    off = export.feed_day(ledger, date(2020, 7, 14))["fourcp"]
    assert off == {"season": True, "probability": None, "reason": "No 4CP outlook was made."}

    lines = export.record_csv(ledger, ledger.days("forecasts")).splitlines()
    assert lines[0].split(",") == list(export.RECORD_COLUMNS)
    assert lines[2].startswith("2020-07-15,")
    assert lines[2].endswith(str(made["probability"]))

    summary = export.fourcp_feed(ledger, DAY, tmp_path / "missing.json")
    assert summary["season"] is True
    assert summary["seasonYear"] == 2020
    assert [d["day"] for d in summary["days"]] == ["2020-07-15"]
    assert json.loads(json.dumps(summary)) == summary


def test_committed_truth_has_four_months_every_year() -> None:
    table = fourcp.truth()
    assert len(table) == 4 * len(range(2015, 2027))
    assert all(table.index.str[5:].isin(["06", "07", "08", "09"]))
    assert all(table["day"].map(lambda d: d.strftime("%Y-%m")) == table.index)
