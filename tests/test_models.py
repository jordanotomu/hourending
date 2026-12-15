from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from hourending import backtest, clock, conformal, metrics, models, panel
from hourending.zones import SYSTEM, ZONES


def test_grid_round_trip_across_both_clock_changes() -> None:
    days = panel.date_range(date(2024, 3, 9), date(2024, 11, 5))
    hours = clock.span_hours(days[0], date(2024, 11, 5))
    series = pd.Series(np.asarray(clock.central_hour(hours), dtype=float), index=hours)
    grid = panel.to_grid(series, days)
    assert not np.isnan(grid).any()
    pd.testing.assert_series_equal(
        panel.from_grid(grid, days), series.rename_axis("hour"), check_freq=False
    )


def test_ridge_recovers_a_line_and_ignores_constant_columns() -> None:
    rng = np.random.default_rng(1)
    x = np.column_stack([rng.normal(size=500), np.ones(500), rng.normal(50, 10, 500)])
    y = 3 + 2 * x[:, 0] - 0.5 * x[:, 2]
    fitted = models.ridge_fit(x, y, np.ones(500), 1e-6)
    np.testing.assert_allclose(fitted, [3, 2, 0, -0.5], atol=1e-5)


def test_conformal_repairs_a_band_that_is_too_narrow() -> None:
    rng = np.random.default_rng(2)
    actual = rng.normal(0, 1, (600, 24))
    raw = np.broadcast_to(np.array([-0.3, 0.0, 0.3]), (600, 24, 3)).copy()
    rows = slice(200, 600)
    levels = (0.1, 0.5, 0.9)
    fixed = conformal.calibrate(raw, actual, rows, models.CalibrationConfig(100), levels)
    before = metrics.coverage(actual[rows], raw[rows][..., 0], raw[rows][..., 2])
    after = metrics.coverage(actual[rows], fixed[..., 0], fixed[..., 2])
    assert before < 30
    assert after == pytest.approx(80, abs=2)


def test_missing_days_do_not_break_calibration() -> None:
    raw = np.zeros((40, 24, 3))
    actual = np.full((40, 24), np.nan)
    out = conformal.calibrate(
        raw, actual, slice(30, 40), models.CalibrationConfig(20), (0.1, 0.5, 0.9)
    )
    np.testing.assert_array_equal(out, 0)


def test_diebold_mariano_sees_a_real_difference_and_not_noise() -> None:
    rng = np.random.default_rng(3)
    a, noise = rng.normal(2, 0.5, 700), rng.normal(0, 0.3, 700)
    assert metrics.diebold_mariano(a, a + noise).p_value > 0.05
    worse = metrics.diebold_mariano(a, a + noise + 0.2)
    assert worse.p_value < 0.001
    assert worse.difference < 0


def test_pinball_is_smallest_at_the_true_quantile() -> None:
    y = np.random.default_rng(4).normal(size=20_000)
    at = {q: metrics.pinball(y, np.full_like(y, q), 0.9) for q in (0.8, 1.2816, 1.8)}
    assert min(at, key=lambda q: at[q]) == 1.2816


def test_pipeline_learns_the_synthetic_world(world: tuple[pd.DataFrame, pd.DataFrame]) -> None:
    p = panel.build(*world, date(2022, 11, 2), date(2024, 3, 20))
    config = models.Config(boosting=models.BoostingConfig(iterations=40))
    first, stop = date(2024, 1, 1), date(2024, 3, 1)
    run = backtest.run(p, [SYSTEM], first, stop, date(2023, 6, 1), config)[SYSTEM]
    rows = p.slice(first, stop)
    actual = p.load[SYSTEM][rows]
    boosted = metrics.mape(actual, np.exp(run.quantiles[rows][..., 2]))
    weekly = metrics.mape(actual, backtest.naive(p, SYSTEM)[rows])
    assert boosted < 3
    assert boosted < weekly
    assert (np.diff(run.quantiles[rows], axis=-1) >= 0).all()


def test_compact_panel_is_identical_after_a_round_trip(
    world: tuple[pd.DataFrame, pd.DataFrame], tmp_path: Path
) -> None:
    p = panel.build(*world, date(2022, 11, 2), date(2023, 4, 1))
    p.load[SYSTEM][5, 3] = np.nan
    panel.to_table(p).to_parquet(tmp_path / "panel.parquet")
    back = panel.from_table(pd.read_parquet(tmp_path / "panel.parquet"))
    assert back.days == p.days
    for name, grid in p.load.items():
        np.testing.assert_array_equal(back.load[name], grid)
    for key, grid in p.weather.items():
        np.testing.assert_array_equal(back.weather[key], grid)
    assert back.weather_published.equals(p.weather_published)

    cut = date(2023, 1, 1)
    halves = [panel.build(*world, a, b) for a, b in ((p.days[0], cut), (cut, date(2023, 4, 1)))]
    joined = panel.join(*halves)
    np.testing.assert_array_equal(joined.load["COAST"], p.load["COAST"])


def test_system_forecast_is_centred_on_the_sum_of_the_zones() -> None:
    levels = (0.1, 0.5, 0.9)
    rng = np.random.default_rng(5)

    def fake(name: str, mw: float) -> backtest.SeriesForecast:
        middle = np.log(mw) + rng.normal(0, 0.01, (3, 24))
        return backtest.SeriesForecast(
            name, middle, np.stack([middle - 0.04, middle, middle + 0.05], axis=-1)
        )

    results = {z: fake(z, 1000.0 * (i + 1)) for i, z in enumerate(ZONES)}
    results[SYSTEM] = fake(SYSTEM, 50_000)
    total = backtest.add_up(results, levels)
    expected = sum(np.exp(results[z].quantiles[..., 1]) for z in ZONES)
    np.testing.assert_allclose(np.exp(total.quantiles[..., 1]), expected)
    np.testing.assert_allclose(total.quantiles[..., 2] - total.quantiles[..., 1], 0.05)
