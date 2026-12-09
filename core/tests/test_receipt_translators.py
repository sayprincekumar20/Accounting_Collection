"""Provider delivery receipts, translated into what the engine understands: delivered, failed, or nothing to do."""

import pytest

from app.intake.receipts import parse_telerivet_status, parse_twilio_status


def tele(**over):
    return {"event": "send_status", "id": "SM123", "status": "delivered", **over}


@pytest.mark.parametrize(
    ("status", "expected"),
    [("delivered", "delivered"), ("failed", "failed"), ("not_delivered", "failed"), ("cancelled", "failed")],
)
def test_telerivet_final_statuses_become_delivered_or_failed(status, expected):
    assert parse_telerivet_status(tele(status=status)) == {
        "provider_message_id": "SM123", "status": expected, "reason": None if expected == "delivered" else status,
    }  # fmt: skip


@pytest.mark.parametrize("status", ["queued", "sent", "failed_queued", "something_new"])
def test_telerivet_in_between_statuses_are_ignored(status):
    assert parse_telerivet_status(tele(status=status)) is None


def test_telerivet_failure_reason_prefers_the_providers_message():
    got = parse_telerivet_status(tele(status="failed", error_message="Insufficient funds"))
    assert got and got["reason"] == "Insufficient funds"


def test_telerivet_ignores_other_events_and_events_without_an_id():
    assert parse_telerivet_status({"event": "incoming_message", "id": "x", "status": "delivered"}) is None
    assert parse_telerivet_status(tele(id="")) is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [("delivered", "delivered"), ("read", "delivered"), ("failed", "failed"), ("undelivered", "failed")],
)
def test_twilio_final_statuses_become_delivered_or_failed(status, expected):
    got = parse_twilio_status({"MessageSid": "SMabc", "MessageStatus": status, "ErrorCode": "63016"})
    assert got == {
        "provider_message_id": "SMabc", "status": expected, "reason": "63016" if expected == "failed" else None,
    }  # fmt: skip


@pytest.mark.parametrize("status", ["queued", "sending", "sent", "accepted", "received", ""])
def test_twilio_in_between_statuses_are_ignored(status):
    assert parse_twilio_status({"MessageSid": "SMabc", "MessageStatus": status}) is None


def test_twilio_status_without_a_sid_is_ignored_and_a_reply_is_not_a_status():
    assert parse_twilio_status({"MessageStatus": "delivered"}) is None
    assert (
        parse_twilio_status({"MessageSid": "SM1", "Body": "hello", "From": "whatsapp:+639171234567"}) is None
    )
