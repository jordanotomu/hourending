"""US holidays that visibly move Texas demand, computed rather than downloaded."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Final

#: Names are stable: they become model features.
NAMES: Final = (
    "new_year",
    "mlk",
    "presidents",
    "good_friday",
    "memorial",
    "independence",
    "labor",
    "thanksgiving",
    "thanksgiving_friday",
    "christmas_eve",
    "christmas",
    "new_year_eve",
)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _easter(year: int) -> date:
    """Gregorian computus (Meeus, Jones, Butcher)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


@lru_cache
def of_year(year: int) -> dict[date, str]:
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    last_monday_may = _nth_weekday(year, 6, 0, 1) - timedelta(days=7)
    return {
        date(year, 1, 1): "new_year",
        _nth_weekday(year, 1, 0, 3): "mlk",
        _nth_weekday(year, 2, 0, 3): "presidents",
        _easter(year) - timedelta(days=2): "good_friday",
        last_monday_may: "memorial",
        date(year, 7, 4): "independence",
        _nth_weekday(year, 9, 0, 1): "labor",
        thanksgiving: "thanksgiving",
        thanksgiving + timedelta(days=1): "thanksgiving_friday",
        date(year, 12, 24): "christmas_eve",
        date(year, 12, 25): "christmas",
        date(year, 12, 31): "new_year_eve",
    }


def name(day: date) -> str | None:
    return of_year(day.year).get(day)


def observed(day: date) -> bool:
    """A weekday off because New Year, July 4 or Christmas fell on a weekend."""
    for offset, weekday in ((1, 0), (-1, 4)):
        actual = day - timedelta(days=offset)
        if day.weekday() == weekday and name(actual) in {"new_year", "independence", "christmas"}:
            return True
    return False
