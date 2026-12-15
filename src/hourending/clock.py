"""Time conventions.

ERCOT labels an hour by when it *ends*: "HE 14:00" covers 13:00 to 14:00 Central, and the last
hour of a day is "24:00". On the spring change the day has 23 hours, on the autumn change it has
25 and one label repeats. Everything past the readers uses the UTC instant at which the hour ends,
so a day is simply a list of 23, 24 or 25 instants and no label is ambiguous.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pandas as pd

CENTRAL = ZoneInfo("America/Chicago")

#: Forecasts for delivery day D must use nothing published after this time on D-1.
ISSUE_TIME = time(14, 30)


def deadline(delivery: date) -> pd.Timestamp:
    """The UTC instant after which no information may enter the forecast for `delivery`."""
    local = datetime.combine(delivery - timedelta(days=1), ISSUE_TIME, tzinfo=CENTRAL)
    return pd.Timestamp(local.astimezone(UTC))


def day_hours(day: date) -> pd.DatetimeIndex:
    """UTC hour-ending instants of one Central day (23, 24 or 25 of them)."""
    return span_hours(day, day + timedelta(days=1))


def span_hours(first: date, stop: date) -> pd.DatetimeIndex:
    """UTC hour-ending instants of the Central days in [first, stop)."""
    start = pd.Timestamp(datetime.combine(first, time(0), tzinfo=CENTRAL).astimezone(UTC))
    end = pd.Timestamp(datetime.combine(stop, time(0), tzinfo=CENTRAL).astimezone(UTC))
    return pd.date_range(start, end, freq="h", inclusive="right")


def delivery_dates(hour_ending: pd.DatetimeIndex) -> pd.Index:
    """The Central calendar day each hour belongs to.

    The hour ending at midnight belongs to the day before, so the label is taken from the start of
    the hour rather than the end.
    """
    starts = hour_ending - pd.Timedelta(hours=1)
    return pd.Index(starts.tz_convert(CENTRAL).date)


def central_hour(hour_ending: pd.DatetimeIndex) -> pd.Index:
    """Hour-ending number, 1 to 24, in Central time. The repeated autumn hour shares its number."""
    starts = hour_ending - pd.Timedelta(hours=1)
    return pd.Index(starts.tz_convert(CENTRAL).hour + 1)


def to_utc(day: date, hour_numbers: list[int]) -> pd.DatetimeIndex:
    """Map one day of ERCOT hour-ending numbers, in file order, to UTC instants.

    Position in the day is the only reading that survives both clock changes, because ERCOT's
    products disagree on which label is skipped in spring. The labels are still checked on every
    ordinary hour so a shuffled or truncated file fails loudly.
    """
    hours = day_hours(day)
    if len(hour_numbers) != len(hours):
        raise ValueError(f"{day}: expected {len(hours)} hours, file has {len(hour_numbers)}")
    if len(hours) == 24 and hour_numbers != list(range(1, 25)):
        raise ValueError(f"{day}: hour labels are not 1 to 24 in order: {hour_numbers}")
    if any(b < a for a, b in pairwise(hour_numbers)):
        raise ValueError(f"{day}: hour labels go backwards: {hour_numbers}")
    return hours
