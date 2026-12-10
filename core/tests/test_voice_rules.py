"""Grace's call windows and the second-call timing (Manila time, Wed-Fri)."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.engine.voice_rules import can_place, is_retryable, second_call_slot

MNL = ZoneInfo("Asia/Manila")


def at(day, hh, mm=0):  # Wed 9 Dec 2026 is day 9
    return datetime(2026, 12, day, hh, mm, tzinfo=MNL).astimezone(UTC)


def test_first_calls_only_between_noon_and_six_on_monday_to_friday():
    assert can_place(at(9, 12, 0), 1) and can_place(at(9, 17, 59), 1)
    assert not can_place(at(9, 11, 59), 1) and not can_place(at(9, 18, 0), 1)
    assert can_place(at(10, 15), 1) and can_place(at(11, 15), 1)  # Thu, Fri
    assert can_place(at(7, 15), 1) and can_place(at(8, 15), 1)  # Mon, Tue (preferred days, Prince 10 Dec)
    assert not can_place(at(12, 15), 1) and not can_place(at(13, 15), 1)  # Sat, Sun


def test_a_second_call_may_run_until_seven():
    assert can_place(at(9, 18, 30), 2) and can_place(at(9, 19, 0), 2)
    assert not can_place(at(9, 19, 1), 2) and not can_place(at(9, 11, 59), 2)


def test_the_second_call_is_two_hours_later_the_same_day_when_it_fits():
    assert second_call_slot(at(9, 12, 30)) == at(9, 14, 30)
    assert second_call_slot(at(9, 17, 0)) == at(9, 19, 0)  # exactly 19:00 still fits


def test_a_miss_late_in_the_day_waits_for_noon_the_next_working_day():
    assert second_call_slot(at(9, 17, 30)) == at(10, 12, 0)  # Wed -> Thu
    assert second_call_slot(at(10, 17, 30)) == at(11, 12, 0)  # Thu -> Fri


def test_on_friday_nothing_is_left_so_the_client_is_reported_as_not_reached():
    assert second_call_slot(at(11, 17, 30)) is None
    assert second_call_slot(at(11, 12, 30)) == at(
        11, 14, 30
    )  # an early Friday miss can still retry the same day


def test_unanswered_busy_voicemail_and_provider_errors_are_retryable_but_a_real_conversation_is_not():
    for r in (
        "customer-busy",
        "customer-did-not-answer",
        "voicemail",
        "twilio-failed-to-connect-call",
        "pipeline-error-x",
    ):
        assert is_retryable(r, "")
    assert not is_retryable("customer-ended-call", "AI: hi\nUser: hello")
    assert not is_retryable("assistant-ended-call", "")
    assert is_retryable("silence-timed-out", "AI: hello?")  # nobody ever spoke
    assert not is_retryable("silence-timed-out", "AI: hello\nUser: yes")


def test_a_monday_miss_late_in_the_day_is_retried_on_tuesday():
    assert second_call_slot(at(7, 17, 30)) == at(8, 12, 0)
