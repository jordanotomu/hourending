"""The tests that matter most: nothing published after the deadline can reach a forecast."""

from __future__ import annotations

from datetime import date
from functools import partial

import numpy as np
import pandas as pd
import pytest

from hourending import backtest, clock, conformal, dataset, guard, models, panel
from hourending.zones import SERIES, SYSTEM

World = tuple[pd.DataFrame, pd.DataFrame]

FIRST, STOP = date(2022, 11, 2), date(2024, 3, 20)
SMALL = models.Config(
    regression=models.RegressionConfig(window_days=300),
    boosting=models.BoostingConfig(window_days=200, iterations=8),
    calibration=models.CalibrationConfig(window_days=20),
)


def _forecast(load: pd.DataFrame, weather: pd.DataFrame, day: date) -> np.ndarray:
    """The full pipeline for one delivery day: regression, boosting, calibration."""
    p = panel.build(load, weather, FIRST, STOP)
    levels = (0.1, 0.5, 0.9)
    run = backtest.run(p, SERIES, date(2024, 2, 20), STOP, date(2023, 9, 1), SMALL, levels, jobs=2)[
        SYSTEM
    ]
    actual = backtest.log_load(p, SYSTEM)
    at = p.position(day)
    return conformal.calibrate(
        run.quantiles, actual, slice(at, at + 1), SMALL.calibration, (0.1, 0.5, 0.9)
    )


@pytest.mark.parametrize("day", [date(2024, 3, 1), date(2024, 3, 11)])
def test_scrambling_everything_after_the_deadline_changes_nothing(world: World, day: date) -> None:
    """Replace every load and bulletin published after 14:30 on D-1 with garbage.

    This does not trust the publication labels on features. If any code path reads the future,
    the forecast moves and the test fails. The first day is a month's first (so training ends at
    its edge) and the second follows the spring clock change.
    """
    load, weather = world
    due = clock.deadline(day)

    late_load = load.copy()
    days = clock.delivery_dates(pd.DatetimeIndex(load.index))
    public = pd.DatetimeIndex([dataset.load_published(d) for d in days])
    late_load.loc[public > due] *= 3.0
    late_weather = weather.copy()
    late_weather.loc[late_weather["published"] > due, ["tmp", "dpt", "wsp", "sky"]] = 1.0
    assert (late_load != load).any(axis=None)
    assert (late_weather["tmp"] != weather["tmp"]).any()

    np.testing.assert_array_equal(
        _forecast(load, weather, day), _forecast(late_load, late_weather, day)
    )


def test_the_scramble_test_can_fail(world: World) -> None:
    """Yesterday's load is public at D's deadline for D-2 only. Corrupting D-2 must show up."""
    load, weather = world
    day = date(2024, 3, 12)
    changed = load.copy()
    changed.loc[clock.day_hours(date(2024, 3, 10))] *= 1.2
    assert not np.array_equal(_forecast(load, weather, day), _forecast(changed, weather, day))


def test_every_feature_is_public_at_the_deadline(world: World) -> None:
    p = panel.build(*world, FIRST, STOP)
    base = np.log(p.load[SYSTEM])
    features = models.boosting_features(p, SYSTEM, base, base * 0)
    design = models.regression_design(p, SYSTEM, SMALL.regression)
    for table in (features, design):
        assert (table.issued_at() <= guard.deadlines(p.days)).all()


def test_yesterdays_load_is_refused(world: World) -> None:
    """D-1's load is published at 06:00 on D, so a one-day lag is leakage."""
    p = panel.build(*world, FIRST, STOP)
    features = guard.FeatureSet(p.days)
    add = partial(features.add, values=panel.lag(p.load[SYSTEM], 1))
    with pytest.raises(guard.LeakageError, match="load_lag1"):
        add("load_lag1", issued=panel.lag_times(p.load_published, 1))


def test_afternoon_weather_run_is_refused(world: World) -> None:
    p = panel.build(*world, FIRST, STOP)
    features = guard.FeatureSet(p.days)
    afternoon = p.weather_published + pd.Timedelta(hours=6)
    with pytest.raises(guard.LeakageError, match="tmp_18z"):
        features.add("tmp_18z", np.zeros((len(p.days), 24)), afternoon)


def test_training_stops_two_days_before_the_first_forecast(world: World) -> None:
    p = panel.build(*world, FIRST, STOP)
    for fold in backtest.month_folds(p, date(2024, 1, 1), date(2024, 3, 1)):
        last_training_day = p.days[fold.train_stop - 1]
        assert (fold.first - last_training_day).days == 2
        assert dataset.load_published(last_training_day) <= clock.deadline(fold.first)
