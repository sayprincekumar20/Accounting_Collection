"""Which day an approved client is texted and called (Prince, 10 Dec): its preferred day if one is still ahead this week,
otherwise Wednesday to Friday; Monday-Sunday week; a day still counts until 17:00 Manila (the end of the text window)."""

from datetime import UTC, date, datetime

import pytest

from app.domain.planning import planned_day

WEEK = datetime(2026, 12, 6, 16, 0, tzinfo=UTC)  # Monday Dec 7 00:00 Manila


def m(day: int, hour: int, minute: int = 0) -> datetime:
    """A Manila time in December 2026 as UTC."""
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC) - (
        datetime(2026, 1, 1, 8) - datetime(2026, 1, 1, 0)
    )


@pytest.mark.parametrize(
    "schedule, approved, want",
    [
        (["Monday"], m(5, 10), (date(2026, 12, 7), "preference")),  # approved Saturday: next week's Monday
        (["Monday"], m(8, 9), (date(2026, 12, 9), "default")),  # Monday already passed: Wednesday
        (["Monday", "Thursday"], m(8, 9), (date(2026, 12, 10), "preference")),  # the next preferred day
        ([], m(7, 9), (date(2026, 12, 9), "default")),  # no preference: Wednesday
        (["Any Day"], m(10, 10), (date(2026, 12, 10), "default")),  # any day = the default days, today
        ("Tuesday", m(7, 9), (date(2026, 12, 8), "preference")),
        (["Thursday"], m(10, 16, 59), (date(2026, 12, 10), "preference")),  # before 17:00: still today
        (["Thursday"], m(10, 17, 30), (date(2026, 12, 11), "default")),  # after 17:00: Friday
        ([], m(11, 18), (None, "no_day_left")),  # Friday evening: nothing left this week
    ],
)
def test_the_planned_day(schedule, approved, want):
    assert planned_day(schedule, approved, WEEK) == want


def test_a_preference_for_the_weekend_only_falls_back_to_the_default_days():
    assert planned_day(["Saturday"], m(7, 9), WEEK) == (date(2026, 12, 9), "default")
