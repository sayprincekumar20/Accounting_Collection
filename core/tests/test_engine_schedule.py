"""Schedule windows in Manila time."""

from datetime import UTC, datetime, timedelta

import pytest

from app.engine.schedule import DEFAULT_WINDOWS, Window, is_due

WED_NOON_TO_SIX = Window("voice", (2, 3, 4), "12:00", "18:00", 3, "Asia/Manila")
WED_ALL_DAY = Window("build", (2,), "00:00", "23:59", 60, "Asia/Manila")


def utc(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=UTC)


def test_wednesday_midnight_manila_is_due_and_tuesday_before_it_is_not():
    assert is_due(WED_ALL_DAY, utc(2026, 12, 8, 16, 0), None)  # Tue 16:00 UTC = Wed 00:00 Manila
    assert not is_due(WED_ALL_DAY, utc(2026, 12, 8, 15, 59), None)  # Tue 23:59 Manila


def test_the_window_edges_are_inclusive_at_the_end_only_to_the_minute():
    assert not is_due(WED_NOON_TO_SIX, utc(2026, 12, 9, 3, 59), None)  # Wed 11:59 Manila
    assert is_due(WED_NOON_TO_SIX, utc(2026, 12, 9, 4, 0), None)  # 12:00
    assert is_due(WED_NOON_TO_SIX, utc(2026, 12, 9, 10, 0), None)  # 18:00
    assert not is_due(WED_NOON_TO_SIX, utc(2026, 12, 9, 10, 1), None)  # 18:01


def test_other_days_are_not_due():
    assert not is_due(WED_NOON_TO_SIX, utc(2026, 12, 8, 6, 0), None)  # Tuesday noon Manila
    assert not is_due(WED_NOON_TO_SIX, utc(2026, 12, 12, 6, 0), None)  # Saturday


def test_the_interval_since_the_last_run_is_respected():
    now = utc(2026, 12, 9, 5, 0)
    assert is_due(WED_NOON_TO_SIX, now, now - timedelta(minutes=3))
    assert not is_due(WED_NOON_TO_SIX, now, now - timedelta(minutes=2))


def test_naive_datetimes_are_refused():
    with pytest.raises(ValueError):
        is_due(WED_ALL_DAY, datetime(2026, 12, 9, 5, 0), None)


def test_the_heartbeat_and_sales_retries_run_and_the_other_jobs_are_seeded_switched_off():
    assert [(w.job, w.enabled) for w in DEFAULT_WINDOWS] == [
        ("heartbeat", True),
        ("queue_build", False),
        ("text_release", False),
        ("quota_release", False),
        ("voice_pump", False),
        ("close_out", False),
        ("health_check", False),
        ("bounce_watch", False),
        ("promise_recheck", False),
        ("silence_watch", False),
        ("weekly_report", False),
        ("weekly_fix_csv", False),
        ("sales_decisions", True),
    ]
