"""Grace's call rules, pure: which moments a call may be placed, when the second call is, which outcomes count as 'not reached'.

Windows (Prince, 7 Dec; Monday-Friday since 10 Dec for preferred days): first calls 12:00-18:00 Mon-Fri Manila; a missed call is retried about 2 hours later the same day, up
to 19:00; otherwise the next working day from 12:00; on Friday there is no next day. The not-reached list of outcomes is copied
from n8n 'Voice Call End Webhook'."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

MNL = ZoneInfo("Asia/Manila")
CALL_DAYS = (0, 1, 2, 3, 4)  # Monday to Friday (a client is called on its planned day)
FIRST_FROM, FIRST_TO, SECOND_TO = time(12, 0), time(18, 0), time(19, 0)
RETRY_GAP = timedelta(hours=2)
RETRYABLE = {
    "customer-busy", "customer-did-not-answer", "voicemail", "customer-did-not-give-microphone-permission",
    "assistant-not-found", "assistant-not-valid", "assistant-request-failed", "assistant-join-timed-out",
    "phone-call-provider-closed-websocket", "twilio-failed-to-connect-call", "twilio-reported-customer-misdialed",
    "vonage-failed-to-connect-call", "vonage-rejected", "vonage-disconnected", "worker-shutdown",
}  # fmt: skip


def is_retryable(ended_reason: str, transcript: str = "") -> bool:
    """Not reached: nobody picked up, a provider error, or silence with nobody ever speaking."""
    if ended_reason in RETRYABLE or "error" in ended_reason:
        return True
    spoke = any(line.strip().lower().startswith(("user:", "customer:")) for line in transcript.splitlines())
    return ended_reason == "silence-timed-out" and not spoke


def can_place(now: datetime, attempt_no: int) -> bool:
    local = now.astimezone(MNL)
    if local.weekday() not in CALL_DAYS:
        return False
    end = FIRST_TO if attempt_no <= 1 else SECOND_TO
    t = local.time()
    return FIRST_FROM <= t < end if attempt_no <= 1 else FIRST_FROM <= t <= end


def second_call_slot(now: datetime) -> datetime | None:
    """When the second call is due, or None when the cycle has no time left for it (the client is then reported)."""
    local = now.astimezone(MNL)
    later = local + RETRY_GAP
    if later.date() == local.date() and FIRST_FROM <= later.time() <= SECOND_TO:
        return later.astimezone(UTC)
    nxt = local + timedelta(days=1)
    if nxt.weekday() in CALL_DAYS:
        return nxt.replace(hour=12, minute=0, second=0, microsecond=0).astimezone(UTC)
    return None
