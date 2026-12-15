"""Scoring a period: every model on the same hours of the same series.

Only hours with a published operational actual count, and the masked week of February 2021 never
does. Every figure in the README and on the site comes from the JSON written here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import numpy as np
import pandas as pd

from hourending import dataset, metrics
from hourending.models import FIRST_LAG, QUANTILES
from hourending.panel import Panel, to_grid

#: Central months. Summer and winter are the months that set ERCOT's peaks.
SEASONS: Final = {
    "winter": (12, 1, 2),
    "spring": (3, 4, 5),
    "summer": (6, 7, 8, 9),
    "autumn": (10, 11),
}


@dataclass(frozen=True)
class Period:
    """Aligned (days, 24) grids for one series over one period."""

    days: list[date]
    actual: np.ndarray
    points: dict[str, np.ndarray]
    quantiles: np.ndarray  # MW, calibrated, (days, 24, quantiles)
    daily_temperature: np.ndarray

    def __post_init__(self) -> None:
        # One model's missing hour is excluded for all, so the comparison is always like for like.
        missing = np.isnan(self.actual)
        for grid in self.points.values():
            missing = missing | np.isnan(grid)
        self.actual[missing] = np.nan

    @property
    def years(self) -> np.ndarray:
        return np.array([d.year for d in self.days])

    def rows(self, mask: np.ndarray) -> Period:
        return Period(
            [d for d, keep in zip(self.days, mask, strict=True) if keep],
            self.actual[mask].copy(),
            {k: v[mask] for k, v in self.points.items()},
            self.quantiles[mask],
            self.daily_temperature[mask],
        )


def scored_actual(panel: Panel, series: str, source: pd.Series, rows: slice) -> np.ndarray:
    """Actual load with hours that have no operational figure removed."""
    days = panel.days[rows]
    operational = (source != "spliced").astype(float)
    grid = to_grid(operational, days)
    actual = panel.load[series][rows].copy()
    actual[grid < 1] = np.nan
    return actual


def point_scores(p: Period) -> dict[str, dict[str, float]]:
    return {
        name: {
            "mape": round(metrics.mape(p.actual, grid), 3),
            "mae": round(metrics.mae(p.actual, grid), 1),
            "bias": round(metrics.bias(p.actual, grid), 1),
        }
        for name, grid in p.points.items()
    }


def interval_scores(p: Period) -> dict[str, float]:
    q = {level: p.quantiles[..., j] for j, level in enumerate(QUANTILES)}
    pinball = [metrics.pinball(p.actual, q[level], level) for level in QUANTILES]
    return {
        "coverage80": round(metrics.coverage(p.actual, q[0.1], q[0.9]), 2),
        "coverage95": round(metrics.coverage(p.actual, q[0.025], q[0.975]), 2),
        "below80": round(100 * float(np.nanmean(_where(p.actual, p.actual < q[0.1]))), 2),
        "above80": round(100 * float(np.nanmean(_where(p.actual, p.actual > q[0.9]))), 2),
        "width80": round(float(np.nanmean(q[0.9] - q[0.1])), 1),
        "width95": round(float(np.nanmean(q[0.975] - q[0.025])), 1),
        "pinball": round(float(np.mean(pinball)), 2),
    }


def _where(actual: np.ndarray, condition: np.ndarray) -> np.ndarray:
    return np.where(np.isnan(actual), np.nan, condition)


def daily_loss(p: Period, name: str) -> np.ndarray:
    """Mean absolute percentage error of each day; NaN for days with no scored hour."""
    error = 100 * np.abs(p.points[name] - p.actual) / p.actual
    count = (~np.isnan(error)).sum(axis=1)
    total = np.nansum(error, axis=1)
    out: np.ndarray = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    return out


def significance(p: Period, ours: str, theirs: str) -> dict[str, float | int]:
    test = metrics.diebold_mariano(daily_loss(p, ours), daily_loss(p, theirs))
    return {
        "difference": round(test.difference, 4),
        "statistic": round(test.statistic, 2),
        "p_value": float(f"{test.p_value:.2g}"),
        "days": test.days,
    }


def summary(p: Period) -> dict[str, Any]:
    out: dict[str, Any] = {
        "hours": int((~np.isnan(p.actual)).sum()),
        "points": point_scores(p),
        "intervals": interval_scores(p),
    }
    if "ercot" in p.points:
        out["against_ercot"] = significance(p, "model", "ercot")
        ours, theirs = daily_loss(p, "model"), daily_loss(p, "ercot")
        known = ~np.isnan(ours) & ~np.isnan(theirs)
        out["days_better_than_ercot"] = round(100 * float((ours[known] < theirs[known]).mean()), 1)
    return out


def extremes(p: Period) -> dict[str, np.ndarray]:
    """The hottest and coldest 5% of days, judged by that day's own forecast mean temperature."""
    low, high = np.nanquantile(p.daily_temperature, [0.05, 0.95])
    return {"coldest 5%": p.daily_temperature <= low, "hottest 5%": p.daily_temperature >= high}


def report(p: Period) -> dict[str, Any]:
    months = np.array([d.month for d in p.days])
    masks: dict[str, dict[str, np.ndarray]] = {
        "year": {str(y): p.years == y for y in sorted(set(p.years))},
        "season": {name: np.isin(months, m) for name, m in SEASONS.items()},
        "extreme": extremes(p),
    }
    out: dict[str, Any] = {"overall": summary(p)}
    for kind, groups in masks.items():
        out[kind] = {name: summary(p.rows(mask)) for name, mask in groups.items()}
    out["hour"] = {
        name: [round(metrics.mape(p.actual[:, h], grid[:, h]), 3) for h in range(24)]
        for name, grid in p.points.items()
    }
    out["hour_coverage80"] = [
        round(metrics.coverage(p.actual[:, h], p.quantiles[:, h, 1], p.quantiles[:, h, 3]), 1)
        for h in range(24)
    ]
    return out


def blend(
    ours: np.ndarray, theirs: np.ndarray, actual: np.ndarray, rows: slice, window: int = 365
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted average of two forecasts, the weight refitted daily on past days only.

    Returns the blend for `rows` and the weight on `ours` each day. This is a separate product:
    it needs ERCOT's forecast, which appears at the deadline itself.
    """
    out = np.full_like(ours[rows], np.nan)
    weights = np.full(rows.stop - rows.start, np.nan)
    for i, day in enumerate(range(rows.start, rows.stop)):
        past = slice(max(day - FIRST_LAG + 1 - window, 0), day - FIRST_LAG + 1)
        gap = (ours[past] - theirs[past]).ravel()
        miss = (actual[past] - theirs[past]).ravel()
        ok = ~np.isnan(gap) & ~np.isnan(miss)
        weight = 0.5 if ok.sum() < 24 * 60 else float(gap[ok] @ miss[ok] / (gap[ok] @ gap[ok]))
        weights[i] = np.clip(weight, 0, 1)
        out[i] = weights[i] * ours[day] + (1 - weights[i]) * theirs[day]
    return out, weights


def operator_grid(operator: pd.DataFrame, panel: Panel) -> np.ndarray:
    """ERCOT's 14:30 forecast of system load on the panel grid, implausible values removed."""
    grid = to_grid(operator["forecast"], panel.days)
    grid[(grid < 15_000) | (grid > 130_000)] = np.nan
    return grid


def not_uri(days: list[date]) -> np.ndarray:
    return ~dataset.is_uri(pd.Index(days))


def mean_temperature(panel: Panel, series: str, rows: slice) -> np.ndarray:
    grid = panel.weather[("GFS", "tmp", series)][rows]
    return np.asarray(np.nanmean(grid, axis=1))
