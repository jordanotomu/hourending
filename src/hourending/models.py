"""The forecasters, simplest first. All of them work on (days, 24) grids of log load.

naive       the same hour a week earlier
vanilla     Tao Hong's benchmark regression: trend, calendar and a cubic in temperature
regression  one ridge regression per hour of the day, plus a correction for its own recent errors
boosting    gradient-boosted quantiles of what the regression still gets wrong
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Final

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from hourending import holidays
from hourending.guard import FeatureSet
from hourending.panel import (
    Panel,
    lag,
    lag_times,
    mean_of_lags,
    shift_hours,
    trailing_mean,
)
from hourending.zones import SYSTEM, ZONES

#: The newest full day of actual load public at 14:30 on D-1 is D-2.
FIRST_LAG: Final = 2

QUANTILES: Final = (0.025, 0.1, 0.5, 0.9, 0.975)

_EPOCH: Final = date(2012, 1, 1)


@dataclass(frozen=True)
class RegressionConfig:
    window_days: int = 1826
    half_life_days: float = 730
    ridge: float = 1.0
    weather: str = "mix"  # "gfs", "nbs" or "mix", the mean of whichever bulletins exist


@dataclass(frozen=True)
class BoostingConfig:
    window_days: int = 1461
    half_life_days: float = 730
    iterations: int = 400
    learning_rate: float = 0.03
    leaves: int = 20
    min_leaf: int = 200
    l2: float = 20.0
    max_features: float = 0.3
    level_days: int = 7


@dataclass(frozen=True)
class CalibrationConfig:
    window_days: int = 120
    neighbours: int = 1


@dataclass(frozen=True)
class Config:
    regression: RegressionConfig = field(default_factory=RegressionConfig)
    boosting: BoostingConfig = field(default_factory=BoostingConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)


# --- Calendar and weather blocks -------------------------------------------------------------


def _by_day(values: np.ndarray) -> np.ndarray:
    """Repeat one value a day across its 24 hours."""
    return np.repeat(values.astype(float)[:, None], 24, axis=1)


def calendar(days: list[date]) -> dict[str, np.ndarray]:
    """Day-level calendar columns. Everything here is known years ahead."""
    out: dict[str, np.ndarray] = {}
    weekday = np.array([d.weekday() for d in days])
    for i, label in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun")):
        out[f"dow_{label}"] = weekday == i
    names = [holidays.name(d) for d in days]
    for name in holidays.NAMES:
        out[f"hol_{name}"] = np.array([n == name for n in names])
    out["hol_observed"] = np.array([holidays.observed(d) for d in days])
    out["year_end"] = np.array(
        [(d.month, d.day) >= (12, 24) or (d.month, d.day) <= (1, 2) for d in days]
    )
    angle = 2 * np.pi * np.array([d.timetuple().tm_yday for d in days]) / 365.25
    for k in (1, 2, 3):
        out[f"sin{k}"] = np.sin(k * angle)
        out[f"cos{k}"] = np.cos(k * angle)
    out["trend"] = np.array([(d - _EPOCH).days / 365.25 for d in days])
    return out


def blended(panel: Panel, variable: str, zone: str, source: str = "mix") -> np.ndarray:
    """GFS MOS, the National Blend, or their mean where both exist."""
    gfs = panel.weather[("GFS", variable, zone)]
    nbs = panel.weather[("NBS", variable, zone)]
    if source == "gfs":
        return gfs
    if source == "nbs":
        return np.where(np.isnan(nbs), gfs, nbs)
    return np.where(np.isnan(nbs), gfs, np.where(np.isnan(gfs), nbs, (gfs + nbs) / 2))


def _hinges(values: np.ndarray, below: tuple[int, ...], above: tuple[int, ...]) -> list[np.ndarray]:
    return [np.maximum(k - values, 0) for k in below] + [np.maximum(values - k, 0) for k in above]


# --- Regression --------------------------------------------------------------------------------


def regression_design(panel: Panel, series: str, config: RegressionConfig) -> FeatureSet:
    """Calendar, trend and a piecewise-linear response to temperature, humidity, wind and cloud."""
    out = FeatureSet(panel.days)
    issued = panel.weather_published
    for name, column in calendar(panel.days).items():
        out.add(name, _by_day(column), None)

    tmp = blended(panel, "tmp", series, config.weather)
    dpt = blended(panel, "dpt", series, config.weather)
    wsp = blended(panel, "wsp", series, config.weather)
    sky = blended(panel, "sky", series, config.weather)
    day_mean = trailing_mean(tmp, 24)
    before = trailing_mean(shift_hours(tmp, 24), 48)

    below, above = (30, 40, 50, 60), (60, 65, 70, 75, 80, 85, 90, 95)
    for name, values, low, high in (
        ("tmp", tmp, below, above),
        ("tmp24", day_mean, (40, 50, 60), (60, 65, 70, 75, 80, 85)),
        ("tmp72", before, (40, 60), (60, 70, 80)),
        ("tmp3", trailing_mean(tmp, 3), (40, 60), (70, 80, 90)),
        ("dpt", dpt, (), (50, 60, 70)),
    ):
        labels = [f"{name}<{k}" for k in low] + [f"{name}>{k}" for k in high]
        for label, hinge in zip(labels, _hinges(values, low, high), strict=True):
            out.add(label, hinge, issued)

    heat, cold = np.maximum(tmp - 65, 0), np.maximum(60 - tmp, 0)
    days = calendar(panel.days)
    weekend = _by_day(days["dow_sat"] | days["dow_sun"])
    trend = _by_day(days["trend"])
    for name, values in {
        "humid_heat": np.maximum(dpt - 60, 0) * heat,
        "wind_cold": wsp * cold,
        "wind_heat": wsp * heat,
        "wind": wsp,
        "cloud": sky,
        "cloud_heat": sky * heat,
        "cloud_cold": sky * cold,
        "weekend_heat": weekend * heat,
        "weekend_cold": weekend * cold,
        "trend_heat": trend * heat,
        "trend_cold": trend * cold,
        "heat_sin": heat * _by_day(days["sin1"]),
        "heat_cos": heat * _by_day(days["cos1"]),
        "cold_sin": cold * _by_day(days["sin1"]),
        "cold_cos": cold * _by_day(days["cos1"]),
    }.items():
        out.add(name, values, issued)
    return out


def vanilla_design(panel: Panel, series: str) -> np.ndarray:
    """Hong's GLMLF-B, the GEFCom2012 benchmark, as (days, 24, features).

    Load ~ trend + month + weekday*hour + f(T) + f(T)*month + f(T)*hour with f a cubic. Hour terms
    are handled by fitting all 24 hours together, as the benchmark does.
    """
    n = len(panel.days)
    tmp = blended(panel, "tmp", series, "gfs") / 50
    days = calendar(panel.days)
    month = np.eye(12)[[d.month - 1 for d in panel.days]][:, None, :].repeat(24, axis=1)
    weekday = np.eye(7)[[d.weekday() for d in panel.days]]
    hour = np.broadcast_to(np.eye(24)[None], (n, 24, 24))
    cubic = np.stack([tmp, tmp**2, tmp**3], axis=-1)
    week_hour = (weekday[:, None, :, None] * hour[:, :, None, :]).reshape(n, 24, -1)
    by_month = (cubic[..., None] * month[:, :, None, :]).reshape(n, 24, -1)
    by_hour = (cubic[..., None] * hour[:, :, None, :]).reshape(n, 24, -1)
    trend = _by_day(days["trend"])[..., None]
    return np.concatenate([trend, month, week_hour, by_month, by_hour], axis=-1)


def decay(age_days: np.ndarray, half_life: float) -> np.ndarray:
    out: np.ndarray = 0.5 ** (age_days / half_life)
    return out


def ridge_fit(x: np.ndarray, y: np.ndarray, weight: np.ndarray, penalty: float) -> np.ndarray:
    """Weighted ridge on standardised columns. Returns intercept followed by raw-scale slopes."""
    w = weight / weight.sum()
    centre, level = w @ x, float(w @ y)
    scale = np.sqrt(w @ (x - centre) ** 2)
    scale[scale < 1e-9] = np.inf  # a constant column gets a zero slope
    z = (x - centre) / scale
    gram = (z * w[:, None]).T @ z
    gram[np.diag_indices_from(gram)] += penalty / len(y)
    slopes = np.linalg.solve(gram, (z * w[:, None]).T @ (y - level)) / scale
    return np.concatenate([[level - centre @ slopes], slopes])


def fit_regression(
    x: np.ndarray, y: np.ndarray, rows: slice, config: RegressionConfig
) -> np.ndarray:
    """One set of coefficients per hour, (24, 1 + features), from the training rows."""
    xs, ys = x[rows], y[rows]
    weight = decay(np.arange(len(ys))[::-1], config.half_life_days)
    out = np.empty((24, x.shape[2] + 1))
    for hour in range(24):
        ok = ~np.isnan(ys[:, hour]) & ~np.isnan(xs[:, hour]).any(axis=1)
        out[hour] = ridge_fit(xs[ok, hour], ys[ok, hour], weight[ok], config.ridge)
    return out


def predict_regression(coefficients: np.ndarray, x: np.ndarray) -> np.ndarray:
    out: np.ndarray = coefficients[None, :, 0] + np.einsum("dhf,hf->dh", x, coefficients[:, 1:])
    return out


# --- Boosting ---------------------------------------------------------------------------------


def recent_level(error: np.ndarray, level_days: int) -> np.ndarray:
    """How far the regression has been off lately: its mean error over the last days with data."""
    return _by_day(
        np.nan_to_num(_row_mean(mean_of_lags(error, FIRST_LAG, FIRST_LAG + level_days - 1)))
    )


def day_mean(values: np.ndarray) -> np.ndarray:
    """Each day's mean over its known hours, repeated across the day."""
    return _by_day(_row_mean(values))


def _row_mean(values: np.ndarray) -> np.ndarray:
    present = ~np.isnan(values)
    count = present.sum(axis=1)
    total = np.where(present, values, 0).sum(axis=1)
    out: np.ndarray = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    return out


def boosting_features(panel: Panel, series: str, base: np.ndarray, error: np.ndarray) -> FeatureSet:
    """Inputs to the boosted stage.

    `base` is the regression's log forecast and `error` its past log errors, both out of sample.
    """
    out = FeatureSet(panel.days)
    weather_at, load_at = panel.weather_published, panel.load_published
    days = calendar(panel.days)
    out.add("hour", np.tile(np.arange(1.0, 25.0), (len(panel.days), 1)), None)
    out.add("weekday", _by_day(np.array([d.weekday() for d in panel.days])), None)
    kind = [holidays.NAMES.index(n) + 1 if (n := holidays.name(d)) else 0 for d in panel.days]
    out.add("holiday", _by_day(np.array(kind)), None)
    near = [
        any(holidays.name(d + timedelta(days=k)) for k in (-1, 1)) or holidays.observed(d)
        for d in panel.days
    ]
    out.add("holiday_near", _by_day(np.array(near)), None)
    out.add("sin1", _by_day(days["sin1"]), None)
    out.add("cos1", _by_day(days["cos1"]), None)

    for model in ("GFS", "NBS"):
        for variable in ("tmp", "dpt", "wsp", "sky"):
            values = panel.weather[(model, variable, series)]
            out.add(f"{model.lower()}_{variable}", values, weather_at)
    tmp = blended(panel, "tmp", series)
    out.add("tmp_3h", trailing_mean(tmp, 3), weather_at)
    out.add("tmp_24h", trailing_mean(tmp, 24), weather_at)
    out.add("tmp_72h", trailing_mean(tmp, 72), weather_at)
    out.add("tmp_high", _by_day(tmp.max(axis=1)), weather_at)
    out.add("tmp_low", _by_day(tmp.min(axis=1)), weather_at)
    out.add("tmp_change_1d", tmp - lag(tmp, 1), weather_at)
    out.add("tmp_change_2d", tmp - lag(tmp, 2), weather_at)
    if series == SYSTEM:
        for zone in ZONES:
            out.add(f"tmp_{zone.lower()}", blended(panel, "tmp", zone), weather_at)

    out.add("base_shape", base - _by_day(base.mean(axis=1)), weather_at)
    for k in (2, 3, 7, 8, 14):
        out.add(f"error_lag{k}", lag(error, k), lag_times(load_at, k))
    daily = day_mean(error)
    for k in (2, 3, 7):
        out.add(f"error_day_lag{k}", lag(daily, k), lag_times(load_at, k))
    for last in (4, 8, 29):
        out.add(
            f"error_mean{last}", mean_of_lags(error, FIRST_LAG, last), lag_times(load_at, FIRST_LAG)
        )
    spread = np.sqrt(mean_of_lags((error - daily) ** 2, FIRST_LAG, 15))
    out.add("error_spread", spread, lag_times(load_at, FIRST_LAG))
    return out


def fit_boosting(
    x: np.ndarray, target: np.ndarray, rows: slice, quantile: float, config: BoostingConfig
) -> HistGradientBoostingRegressor:
    xs, ys = x[rows], target[rows]
    age = np.repeat(np.arange(len(ys))[::-1], 24)
    flat_x, flat_y = xs.reshape(-1, xs.shape[-1]), ys.reshape(-1)
    ok = ~np.isnan(flat_y)
    model = HistGradientBoostingRegressor(
        loss="quantile",
        quantile=quantile,
        max_iter=config.iterations,
        learning_rate=config.learning_rate,
        max_leaf_nodes=config.leaves,
        min_samples_leaf=config.min_leaf,
        l2_regularization=config.l2,
        max_features=config.max_features,
        early_stopping=False,
        random_state=7,
    )
    model.fit(flat_x[ok], flat_y[ok], sample_weight=decay(age[ok], config.half_life_days))
    return model


def predict_boosting(model: HistGradientBoostingRegressor, x: np.ndarray) -> np.ndarray:
    flat = model.predict(x.reshape(-1, x.shape[-1]))
    return np.asarray(flat, dtype=float).reshape(x.shape[:2])
