from datetime import date

import pandas as pd
import pytest

from hourending import clock


def test_ordinary_day_runs_from_1_to_24() -> None:
    hours = clock.day_hours(date(2024, 1, 10))
    assert len(hours) == 24
    assert hours[0] == pd.Timestamp("2024-01-10 07:00", tz="UTC")
    assert list(clock.central_hour(hours)) == list(range(1, 25))


def test_hour_ending_midnight_belongs_to_the_day_it_closes() -> None:
    hours = clock.day_hours(date(2024, 1, 10))
    assert hours[-1] == pd.Timestamp("2024-01-11 06:00", tz="UTC")
    assert set(clock.delivery_dates(hours)) == {date(2024, 1, 10)}


@pytest.mark.parametrize(
    ("day", "count"), [(date(2024, 3, 10), 23), (date(2024, 11, 3), 25), (date(2024, 7, 1), 24)]
)
def test_clock_changes(day: date, count: int) -> None:
    assert len(clock.day_hours(day)) == count


def test_repeated_autumn_hour_maps_to_two_instants() -> None:
    hours = clock.to_utc(date(2024, 11, 3), [1, 2, 2, *range(3, 25)])
    assert hours.is_unique
    assert list(clock.central_hour(hours))[:4] == [1, 2, 2, 3]


def test_both_spring_labelings_give_the_same_instants() -> None:
    day = date(2016, 3, 13)
    skips_two = clock.to_utc(day, [1, *range(3, 25)])
    skips_three = clock.to_utc(day, [1, 2, *range(4, 25)])
    assert skips_two.equals(skips_three)


@pytest.mark.parametrize(
    "numbers", [list(range(1, 24)), [2, 1, *range(3, 25)], [1, 1, *range(3, 25)]]
)
def test_damaged_days_are_refused(numbers: list[int]) -> None:
    with pytest.raises(ValueError, match="2024-01-10"):
        clock.to_utc(date(2024, 1, 10), numbers)


def test_deadline_follows_central_time_not_a_fixed_offset() -> None:
    assert clock.deadline(date(2024, 1, 10)) == pd.Timestamp("2024-01-09 20:30", tz="UTC")
    assert clock.deadline(date(2024, 7, 10)) == pd.Timestamp("2024-07-09 19:30", tz="UTC")
    # Delivery on the spring change itself: the deadline is still on standard time.
    assert clock.deadline(date(2024, 3, 10)) == pd.Timestamp("2024-03-09 20:30", tz="UTC")
