"""The leakage guard.

Every model input is stored with the instant it became public. Adding one that was published after
14:30 Central on the day before delivery raises immediately, so a leaking feature cannot be built,
let alone trained on. The labels themselves are checked by a separate test that scrambles every
input published after the deadline and requires the forecast not to move (tests/test_leakage.py).
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from hourending import clock


class LeakageError(RuntimeError):
    """An input would not have been public when the forecast was due."""


def deadlines(days: list[date]) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([clock.deadline(d) for d in days])


def require_public(name: str, issued: pd.DatetimeIndex, due: pd.DatetimeIndex) -> None:
    """Raise if any `issued` instant falls after its deadline. Missing inputs are allowed."""
    late = np.flatnonzero(np.asarray(issued > due))
    if len(late):
        i = int(late[0])
        raise LeakageError(
            f"{name}: published {issued[i]:%Y-%m-%d %H:%M} UTC, after the {due[i]:%Y-%m-%d %H:%M} "
            f"UTC deadline ({len(late)} of {len(due)} days affected)"
        )


class FeatureSet:
    """Named day-by-hour arrays that refuse late information."""

    def __init__(self, days: list[date]) -> None:
        self.days = days
        self.due = deadlines(days)
        self._values: dict[str, np.ndarray] = {}
        self._issued: dict[str, pd.DatetimeIndex] = {}

    def add(self, name: str, values: np.ndarray, issued: pd.DatetimeIndex | None) -> None:
        """`values` is (days, 24). `issued` is one instant a day; None means known years ahead,
        which is true only of the calendar."""
        if name in self._values:
            raise ValueError(f"feature {name!r} added twice")
        if values.shape != (len(self.days), 24):
            raise ValueError(f"{name}: shape {values.shape}, expected ({len(self.days)}, 24)")
        if issued is None:
            issued = pd.DatetimeIndex([pd.Timestamp(0, tz="UTC")] * len(self.days))
        require_public(name, issued, self.due)
        self._values[name] = values
        self._issued[name] = issued

    @property
    def names(self) -> list[str]:
        return list(self._values)

    def issued_at(self) -> pd.DatetimeIndex:
        """The newest input behind each day's row."""
        table = pd.DataFrame({name: at for name, at in self._issued.items()})
        return pd.DatetimeIndex(table.max(axis=1))

    def cube(self) -> np.ndarray:
        """(days, 24, features)"""
        return np.stack(list(self._values.values()), axis=-1)
