"""Provider delivery receipts, translated into the engine's two outcomes: 'delivered' or 'failed'. Anything in between
(queued, sent, ...) is not an outcome yet and returns None. Pure functions: no database, no network, nothing is sent."""

from typing import Any

TELERIVET_FAILED = {
    "failed",
    "not_delivered",
    "cancelled",
}  # 'failed_queued' is still being retried by the gateway
TWILIO_DELIVERED = {"delivered", "read"}
TWILIO_FAILED = {"failed", "undelivered"}


def _s(v: Any) -> str:
    return str(v or "").strip()


def parse_telerivet_status(body: dict[str, Any]) -> dict[str, Any] | None:
    """The SMS/Viber gateway's 'send_status' event."""
    if body.get("event") != "send_status" or not _s(body.get("id")):
        return None
    status = _s(body.get("status")).lower()
    if status == "delivered":
        return {"provider_message_id": _s(body["id"]), "status": "delivered", "reason": None}
    if status in TELERIVET_FAILED:
        return {"provider_message_id": _s(body["id"]), "status": "failed",
                "reason": _s(body.get("error_message")) or status}  # fmt: skip
    return None


def parse_twilio_status(form: dict[str, Any]) -> dict[str, Any] | None:
    """The WhatsApp provider's status callback (MessageSid + MessageStatus)."""
    sid, status = _s(form.get("MessageSid")), _s(form.get("MessageStatus")).lower()
    if not sid:
        return None
    if status in TWILIO_DELIVERED:
        return {"provider_message_id": sid, "status": "delivered", "reason": None}
    if status in TWILIO_FAILED:
        return {"provider_message_id": sid, "status": "failed", "reason": _s(form.get("ErrorCode")) or status}
    return None
