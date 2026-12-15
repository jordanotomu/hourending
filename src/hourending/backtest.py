"""Rolling-origin backtest.

At the start of each month every model is refitted on the days whose load was public at that
month's first deadline, then forecasts each day of the month from its own morning's information.
The live job calls the same functions for the current month, so the two cannot drift apart.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from hourending import guard, models
from hourending.models import QUANTILES, Config
from hourending.panel import Panel, from_grid, lag
from hourending.zones import SYSTEM, ZONES


@dataclass(frozen=True)
class Fold:
    """One retraining: fit on rows [train_stop - window, train_stop), forecast `rows`."""

    first: date
    train_stop: int
    rows: slice


def month_folds(panel: Panel, first: date, stop: date) -> list[Fold]:
    folds = []
    start = first
    while start < stop:
        following = (start.replace(day=1) + pd.DateOffset(months=1)).date()
        end = min(following, stop)
        # D-1's load is not public at the deadline for D, so training ends with D-2.
        train_stop = panel.position(start) - models.FIRST_LAG + 1
        if train_stop > 0:
            due = guard.deadlines([start])
            guard.require_public("training load", panel.load_published[[train_stop - 1]], due)
        folds.append(Fold(start, train_stop, panel.slice(start, end)))
        start = end
    return folds


def window(fold: Fold, days: int, earliest: int = 0) -> slice:
    return slice(max(fold.train_stop - days, earliest), fold.train_stop)


def log_load(panel: Panel, series: str) -> np.ndarray:
    return np.log(panel.load[series])


def regression_chain(
    panel: Panel,
    series: str,
    first: date,
    stop: date,
    config: Config,
    last_refit: date | None = None,
) -> np.ndarray:
    """Out-of-sample log forecasts from the regression for every day in [first, stop).

    `last_refit` stops the monthly retraining at that date, for the ablation that needs it.
    """
    x = models.regression_design(panel, series, config.regression).cube()
    y = log_load(panel, series)
    base = np.full_like(y, np.nan)
    coefficients = np.empty(0)
    for fold in month_folds(panel, first, stop):
        if last_refit is None or fold.first <= last_refit:
            rows = window(fold, config.regression.window_days)
            coefficients = models.fit_regression(x, y, rows, config.regression)
        base[fold.rows] = models.predict_regression(coefficients, x[fold.rows])
    return base


@dataclass(frozen=True)
class Stage:
    """Everything the boosted stage needs, computed once for the whole span."""

    base: np.ndarray
    level: np.ndarray
    features: np.ndarray
    names: list[str]
    target: np.ndarray
    earliest: int


def prepare(
    panel: Panel,
    series: str,
    chain_from: date,
    stop: date,
    config: Config,
    last_refit: date | None = None,
) -> Stage:
    base = regression_chain(panel, series, chain_from, stop, config, last_refit)
    error = log_load(panel, series) - base
    level = models.recent_level(error, config.boosting.level_days)
    features = models.boosting_features(panel, series, base, error)
    return Stage(
        base=base,
        level=level,
        features=features.cube(),
        names=features.names,
        target=error - level,
        earliest=panel.position(chain_from),
    )


def boost_fold(
    stage: Stage, fold: Fold, config: Config, quantiles: Iterable[float] = QUANTILES
) -> np.ndarray:
    """Uncalibrated log-load quantiles for one month, (days, 24, quantiles), in order."""
    columns = [boost_quantile(stage, fold, config, q) for q in quantiles]
    return in_order(np.stack(columns, axis=-1))


def boost_quantile(stage: Stage, fold: Fold, config: Config, quantile: float) -> np.ndarray:
    rows = window(fold, config.boosting.window_days, stage.earliest)
    model = models.fit_boosting(stage.features, stage.target, rows, quantile, config.boosting)
    shift = models.predict_boosting(model, stage.features[fold.rows])
    out: np.ndarray = stage.base[fold.rows] + stage.level[fold.rows] + shift
    return out


def in_order(quantiles: np.ndarray) -> np.ndarray:
    """Separately fitted quantiles can cross; sorting them never hurts pinball loss."""
    return np.sort(quantiles, axis=-1)


@dataclass(frozen=True)
class SeriesForecast:
    """Log-scale forecasts on the full panel grid; days not forecast are missing."""

    series: str
    regression: np.ndarray
    quantiles: np.ndarray


def fit_folds(
    panel: Panel,
    series: Iterable[str],
    folds: list[Fold],
    chain_from: date,
    stop: date,
    config: Config,
    quantiles: tuple[float, ...] = QUANTILES,
    jobs: int = -1,
) -> dict[str, SeriesForecast]:
    """Forecast the days of the given folds for each series. Fits run in parallel."""
    names = list(series)
    stages = {s: prepare(panel, s, chain_from, stop, config) for s in names}
    keys = [(s, f, q) for s in names for f in folds for q in range(len(quantiles))]
    fitted: list[np.ndarray] = Parallel(n_jobs=jobs)(
        delayed(boost_quantile)(stages[s], f, config, quantiles[q]) for s, f, q in keys
    )
    out = {s: np.full((len(panel.days), 24, len(quantiles)), np.nan) for s in names}
    for (s, fold, q), values in zip(keys, fitted, strict=True):
        out[s][fold.rows, :, q] = values
    results = {
        s: SeriesForecast(s, stages[s].base + stages[s].level, in_order(out[s])) for s in names
    }
    if SYSTEM in results and set(ZONES) <= set(results):
        results[SYSTEM] = add_up(results, quantiles)
    return results


def add_up(results: dict[str, SeriesForecast], quantiles: tuple[float, ...]) -> SeriesForecast:
    """The system forecast, centred on the sum of the zones.

    Dallas can be freezing while Houston is mild, and one average temperature cannot say so, which
    is why the zones' sum beats a model of the total. Quantiles do not add, though: zone errors
    partly cancel. So the centre comes from the zones and the shape of the band around it from the
    model fitted to the total. Calibration then works on the combination.
    """
    direct = results[SYSTEM]
    middle = quantiles.index(0.5)
    centre = np.log(np.sum([np.exp(results[z].quantiles[..., middle]) for z in ZONES], axis=0))
    spread = direct.quantiles - direct.quantiles[..., middle : middle + 1]
    return SeriesForecast(
        SYSTEM,
        np.log(np.sum([np.exp(results[z].regression) for z in ZONES], axis=0)),
        centre[..., None] + spread,
    )


def run(
    panel: Panel,
    series: Iterable[str],
    first: date,
    stop: date,
    chain_from: date,
    config: Config,
    quantiles: tuple[float, ...] = QUANTILES,
    jobs: int = -1,
) -> dict[str, SeriesForecast]:
    """Forecast every day in [first, stop)."""
    folds = month_folds(panel, first, stop)
    return fit_folds(panel, series, folds, chain_from, stop, config, quantiles, jobs)


def naive(panel: Panel, series: str) -> np.ndarray:
    """MW from the same hour one week earlier."""
    return lag(panel.load[series], 7)


def vanilla(panel: Panel, series: str, first: date, stop: date, window_days: int) -> np.ndarray:
    """MW from Hong's benchmark regression, refitted monthly like everything else."""
    x = models.vanilla_design(panel, series)
    y = panel.load[series]
    out = np.full_like(y, np.nan)
    for fold in month_folds(panel, first, stop):
        rows = window(fold, window_days)
        flat_x, flat_y = x[rows].reshape(-1, x.shape[-1]), y[rows].reshape(-1)
        ok = ~np.isnan(flat_y) & ~np.isnan(flat_x).any(axis=1)
        fitted = models.ridge_fit(flat_x[ok], flat_y[ok], np.ones(int(ok.sum())), 1e-3)
        out[fold.rows] = models.predict_regression(
            np.broadcast_to(fitted, (24, len(fitted))), x[fold.rows]
        )
    return out


def to_series(grid: np.ndarray, panel: Panel, first: date, stop: date) -> pd.Series:
    rows = panel.slice(first, stop)
    return from_grid(grid[rows], panel.days[rows])
