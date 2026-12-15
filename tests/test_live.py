"""The daily job end to end on the synthetic world, with a feed that can be made to fail."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from hourending import backtest, clock, conformal, live, models, panel, weather
from hourending.zones import SERIES, SYSTEM

World = tuple[pd.DataFrame, pd.DataFrame]

START, CUT = date(2022, 11, 2), date(2024, 2, 21)
CHAIN = date(2023, 6, 1)
CONFIG = models.Config(
    regression=models.RegressionConfig(window_days=300),
    boosting=models.BoostingConfig(window_days=200, iterations=15),
    calibration=models.CalibrationConfig(window_days=20),
)


@dataclass
class FakeFeed:
    world: World
    down: set[str] = field(default_factory=set)
    calls: list[str] = field(default_factory=list)

    def actual(self, day: date) -> live.Table | None:
        self.calls.append(f"actual {day}")
        if "actual" in self.down:
            return None
        return live.Table(self.world[0].loc[clock.day_hours(day), list(SERIES)], "fake", None)

    def operator(self, day: date, issued_by: pd.Timestamp) -> live.Table | None:
        if "operator" in self.down:
            return None
        table = self.world[0].loc[clock.day_hours(day), list(SERIES)] * 1.02
        return live.Table(table, "fake", str(issued_by))

    def bulletins(self, day: date) -> pd.DataFrame:
        runs = self.world[1]["run"].dt.date
        return self.world[1][runs == day - timedelta(days=1)]


@pytest.fixture(scope="module")
def history(world: World) -> tuple[panel.Panel, pd.DataFrame]:
    """A panel up to CUT and the backtest's raw quantiles for its last weeks."""
    p = panel.build(*world, START, CUT)
    first = date(2024, 1, 25)
    out = backtest.run(p, SERIES, first, CUT, CHAIN, CONFIG)
    return p, live.quantile_table(p, out, first, CUT)


def _run(
    root: Path, feed: FakeFeed, history: tuple[panel.Panel, pd.DataFrame], at: str
) -> tuple[live.Ledger, dict[str, object]]:
    ledger = live.Ledger(root)
    now = pd.Timestamp(at, tz="America/Chicago").tz_convert("UTC")
    return ledger, live.run(ledger, feed, *history, now, CONFIG, chain_from=CHAIN, jobs=1)


def _contents(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*.json"))}


def test_issues_once_then_scores_without_touching_the_past(
    world: World, history: tuple[panel.Panel, pd.DataFrame], tmp_path: Path
) -> None:
    feed = FakeFeed(world)
    ledger, first = _run(tmp_path, feed, history, "2024-02-23 12:30")
    assert first == {"issued": date(2024, 2, 24), "scored": []}
    body = ledger.read("forecasts", date(2024, 2, 24))
    assert body["late"] is False
    assert body["inputs"]["load_through"] == "2024-02-22"
    assert len(body["series"][SYSTEM]["p50"]) == 24
    before = _contents(tmp_path)

    _, again = _run(tmp_path, feed, history, "2024-02-23 13:45")
    assert again == {"issued": None, "scored": []}
    assert _contents(tmp_path) == before, "a second run changes nothing"

    _, later = _run(tmp_path, feed, history, "2024-02-25 12:30")
    assert later == {"issued": date(2024, 2, 26), "scored": [date(2024, 2, 24)]}
    after = _contents(tmp_path)
    assert {k: after[k] for k in before} == before, "old files are untouched"
    score = ledger.read("scores", date(2024, 2, 24))["series"][SYSTEM]
    assert score["model"]["mape"] < 4
    assert score["ercot"]["mape"] == pytest.approx(2, abs=0.01)


def test_live_forecast_equals_the_backtest(
    world: World, history: tuple[panel.Panel, pd.DataFrame], tmp_path: Path
) -> None:
    """The published record is only comparable with the backtest if both run the same model."""
    day = date(2024, 2, 23)
    ledger, _ = _run(tmp_path, FakeFeed(world), history, "2024-02-22 12:30")
    issued = ledger.read("forecasts", day)["series"][SYSTEM]

    p = panel.build(*world, START, day + timedelta(days=1))
    run = backtest.run(p, [SYSTEM], date(2024, 1, 25), day + timedelta(days=1), CHAIN, CONFIG)
    rows = p.slice(day, day + timedelta(days=1))
    actual = backtest.log_load(p, SYSTEM)
    fixed = conformal.calibrate(run[SYSTEM].quantiles, actual, rows, CONFIG.calibration)
    np.testing.assert_allclose(issued["p50"], np.exp(fixed[0, :, 2]), rtol=2e-5)
    # The band may differ slightly: the live job never made a forecast for the 21st, the day between
    # the end of history and its first issue, so that day is missing from its calibration window.
    np.testing.assert_allclose(issued["p10"], np.exp(fixed[0, :, 1]), rtol=5e-3)


def test_after_the_deadline_is_marked_late(
    world: World, history: tuple[panel.Panel, pd.DataFrame], tmp_path: Path
) -> None:
    ledger, _ = _run(tmp_path, FakeFeed(world), history, "2024-02-22 16:10")
    assert ledger.read("forecasts", date(2024, 2, 23))["late"] is True


def test_missing_sources_delay_scoring_but_not_the_forecast(
    world: World, history: tuple[panel.Panel, pd.DataFrame], tmp_path: Path
) -> None:
    feed = FakeFeed(world, down={"operator"})
    ledger, _ = _run(tmp_path, feed, history, "2024-02-22 12:30")
    assert ledger.read("forecasts", date(2024, 2, 23))["ercot_at_issue"] is None
    feed.down = {"actual"}
    _, second = _run(tmp_path, feed, history, "2024-02-24 12:30")
    assert second == {"issued": date(2024, 2, 25), "scored": []}
    assert ledger.read("forecasts", date(2024, 2, 25))["inputs"]["load_through"] == "2024-02-21"
    feed.down = set()
    _, third = _run(tmp_path, feed, history, "2024-02-24 17:30")
    assert third == {"issued": None, "scored": [date(2024, 2, 23)]}


def test_files_cannot_be_overwritten(tmp_path: Path) -> None:
    ledger = live.Ledger(tmp_path)
    ledger.write("scores", date(2024, 1, 1), {"a": [1, 2]})
    with pytest.raises(FileExistsError):
        ledger.write("scores", date(2024, 1, 1), {"a": [3]})
    assert ledger.read("scores", date(2024, 1, 1)) == {"a": [1, 2]}


def test_stored_weather_matches_the_panel(world: World) -> None:
    day = date(2024, 3, 10)  # 23 hours
    eve = world[1][world[1]["run"].dt.date == day - timedelta(days=1)]
    stored = json.loads(json.dumps(live.weather_record(day, eve)))
    p = panel.build(*world, day, day + timedelta(days=1))
    for key in weather.day_ahead(eve, [day]).values.columns:
        np.testing.assert_allclose(stored["hourly"][":".join(key)], p.weather[key][0], atol=1e-9)
