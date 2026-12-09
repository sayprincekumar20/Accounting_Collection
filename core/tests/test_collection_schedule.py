"""The Zoho picklist value is 'Any Days' (with an s). The engine must read the schedule the way the dashboard does."""

import pytest

from app.domain.schedule import schedule_allows


@pytest.mark.parametrize("value", [["Any Days"], ["Any Day"], ["anyday"], ["any"], ["ANY DAYS"], "Any Days"])
def test_any_day_in_every_spelling_is_allowed_on_any_weekday(value):
    assert all(schedule_allows(value, d) for d in ("Monday", "Wednesday", "Sunday"))


def test_no_schedule_or_an_unreadable_one_is_allowed():
    assert (
        schedule_allows([], "Wednesday")
        and schedule_allows(None, "Wednesday")
        and schedule_allows([""], "Friday")
    )
    assert schedule_allows(["whenever"], "Wednesday")


@pytest.mark.parametrize(
    ("value", "day", "ok"),
    [
        (["Wednesday"], "Wednesday", True),
        (["Monday", "Friday"], "Wednesday", False),
        (["Monday", "Friday"], "Friday", True),
        (["Wed"], "Wednesday", True),
        (["Thurs"], "Thursday", True),
        (["Monday, Wednesday"], "Wednesday", True),
        (["Tuesday"], "Wednesday", False),
    ],
)
def test_listed_days_only_allow_those_days(value, day, ok):
    assert schedule_allows(value, day) is ok
