"""Scores and the significance test."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


def mae(actual: np.ndarray, forecast: np.ndarray) -> float:
    return float(np.nanmean(np.abs(forecast - actual)))


def mape(actual: np.ndarray, forecast: np.ndarray) -> float:
    """Percent."""
    return float(100 * np.nanmean(np.abs(forecast - actual) / actual))


def bias(actual: np.ndarray, forecast: np.ndarray) -> float:
    return float(np.nanmean(forecast - actual))


def pinball(actual: np.ndarray, quantile_forecast: np.ndarray, level: float) -> float:
    gap = actual - quantile_forecast
    return float(np.nanmean(np.maximum(level * gap, (level - 1) * gap)))


def coverage(actual: np.ndarray, low: np.ndarray, high: np.ndarray) -> float:
    """Percent of actuals inside [low, high]."""
    known = ~np.isnan(actual) & ~np.isnan(low) & ~np.isnan(high)
    inside = (actual >= low) & (actual <= high)
    return float(100 * inside[known].mean())


@dataclass(frozen=True)
class DieboldMariano:
    """`difference` is the mean of loss(a) - loss(b): negative means a is better."""

    difference: float
    statistic: float
    p_value: float
    days: int


def diebold_mariano(loss_a: np.ndarray, loss_b: np.ndarray, lags: int = 7) -> DieboldMariano:
    """Two-sided test that two daily loss series have the same mean.

    One forecast is issued a day, so its 24 hourly errors are not independent evidence. Losses are
    averaged to one number a day first, and the variance allows a week of autocorrelation
    (Newey-West, with the small-sample correction of Harvey, Leybourne and Newbold).
    """
    d = loss_a - loss_b
    d = d[~np.isnan(d)]
    n = len(d)
    centred = d - d.mean()
    variance = float(centred @ centred) / n
    for k in range(1, lags + 1):
        variance += 2 * (1 - k / (lags + 1)) * float(centred[k:] @ centred[:-k]) / n
    h = lags + 1
    correction = np.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    statistic = float(d.mean() / np.sqrt(variance / n) * correction)
    p = float(2 * stats.t.sf(abs(statistic), df=n - 1))
    return DieboldMariano(float(d.mean()), statistic, p, n)
