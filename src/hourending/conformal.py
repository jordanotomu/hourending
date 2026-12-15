"""Interval calibration by conformalised quantile regression.

Boosted quantiles are fitted to in-sample loss, so their intervals come out too narrow. For each
day the margins by which recent actuals escaped the raw band are collected, and the band is moved
by the margin that would have covered the right share of them. Only days whose load was public at
the deadline are used, so the calibration window ends at D-2 and rolls forward daily.

The two edges are moved separately. Load errors are lopsided (a missed heat wave is worse than a
missed mild day), and one symmetric margin would hide that.
"""

from __future__ import annotations

import numpy as np

from hourending.models import FIRST_LAG, QUANTILES, CalibrationConfig


def _margin(scores: np.ndarray, level: float) -> float:
    """The conformal quantile: the ceil((n+1) * level)-th smallest score."""
    ordered = np.sort(scores[~np.isnan(scores)])
    if len(ordered) == 0:
        return 0.0
    rank = int(np.ceil((len(ordered) + 1) * level))
    return float(ordered[min(rank, len(ordered)) - 1])


def calibrate(
    raw: np.ndarray,
    actual: np.ndarray,
    rows: slice,
    config: CalibrationConfig,
    levels: tuple[float, ...] = QUANTILES,
) -> np.ndarray:
    """Calibrated copies of `raw[rows]`, all on the log scale.

    `raw` is (days, 24, quantiles) and `actual` is (days, 24). Each hour is calibrated on itself
    and its `neighbours` either side, which trades a little sharpness in time for more scores.
    """
    out = raw[rows].copy()
    start = rows.start
    for i in range(out.shape[0]):
        day = start + i
        history = slice(max(day - FIRST_LAG + 1 - config.window_days, 0), day - FIRST_LAG + 1)
        for j, level in enumerate(levels):
            if level == 0.5:
                continue
            lower = level < 0.5
            gap = raw[history, :, j] - actual[history]
            scores = gap if lower else -gap
            for hour in range(24):
                near = slice(max(hour - config.neighbours, 0), hour + config.neighbours + 1)
                margin = _margin(scores[:, near].ravel(), 1 - level if lower else level)
                out[i, hour, j] += -margin if lower else margin
    return np.sort(out, axis=-1)
