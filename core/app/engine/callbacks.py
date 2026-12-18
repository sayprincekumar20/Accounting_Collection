"""A customer calls back RGF Voice - PH, the number Grace calls from. The Sales callback router (n8n, owned by Sales)
speaks the outgoing-only notice and hands callers who are not sales leads to /v1/webhooks/voice/ar-callback. An AR
client gets ONE thank-you SMS per 6 hours; an unknown number gets no text. Every caller shows in To do -> Calls until AR
marks it done, and a new call opens it again. Nobody is called back automatically. While outbound is locked the caller
is still recorded and still shows in To do; only the SMS is held back. (Design approved by Prince, 18 Dec 2026.)"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.intake.channels import client_by_phone, phone_key
from app.models import CallbackLog
from app.outbound import OutboundDisabled

SMS_GAP = timedelta(hours=6)
NOTICE = (
    "Thank you for calling Rare Global Food. This line is for outgoing calls only. We'll send you a text, and our "
    "Accounts Receivable team will call you back shortly. Have a good day!"
)
NOTICE_UNKNOWN = (
    "Thank you for calling Rare Global Food. This line is for outgoing calls only, so we are unable to take your call "
    "here. Please contact your Rare Global Food representative. Have a good day!"
)
SMS_TEXT = "Thank you for calling Rare Global Food. Our Accounts Receivable team will call you back shortly about your account."


def notice_assistant(known: bool = True) -> dict[str, Any]:
    """The answer to Vapi's assistant-request: speak the notice and hang up. Only an AR client is promised a text."""
    return {
        "assistant": {
            "name": "RGF Outbound Line Notice",
            "firstMessage": NOTICE if known else NOTICE_UNKNOWN,
            "firstMessageMode": "assistant-speaks-first",
            "voice": {"provider": "vapi", "voiceId": "Clara"},
            "model": {
                "provider": "openai",
                "model": "gpt-4o-mini",
                "temperature": 0.2,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are an automated notice line. The notice has already been spoken. This line is "
                        "outgoing-only and cannot take messages. If the caller says anything, say once: Thank you, and "
                        "have a good day! Then end the call.",
                    }
                ],
                "tools": [{"type": "endCall"}],
            },
            "transcriber": {"provider": "deepgram", "model": "nova-3", "language": "en"},
            "endCallPhrases": ["have a good day"],
            "maxDurationSeconds": 40,
            "silenceTimeoutSeconds": 10,
            "serverMessages": [],
        }
    }


def handle_callback(
    session: Session, settings: Settings, *, phone_raw: Any, call_id: str, clients: list[dict[str, Any]],
    now: datetime, dry_run: bool, send: Callable[..., dict[str, Any]],
) -> dict[str, Any]:  # fmt: skip
    phone = phone_key(phone_raw)
    own = {phone_key(settings.sms_own_number)} - {""}
    if not phone or phone in own:
        return {"result": "ignored", "known": False}
    client = client_by_phone(clients, phone)
    client_id, name = (client["client_id"], client["client_name"]) if client else ("", "")
    row = session.get(CallbackLog, phone) or CallbackLog(phone=phone, call_count=0, sms_count=0)
    session.add(row)
    due = row.last_sms_at is None or now - row.last_sms_at >= SMS_GAP
    row.client_id, row.client_name, row.last_call_at, row.last_call_id = client_id, name, now, call_id
    row.call_count = (row.call_count or 0) + 1
    row.done_at, row.done_by = None, None  # a new call puts it back in To do
    if dry_run:
        result = "dry_run"
    elif not client:
        result = "unknown_caller"
    elif not due:
        result = "sms_suppressed"
    else:
        try:
            send("sms", {"phone": phone}, SMS_TEXT)
            row.last_sms_at, row.sms_count, result = now, (row.sms_count or 0) + 1, "sms_sent"
        except OutboundDisabled:
            result = "sms_locked"
        except Exception:  # a failed text must not lose the call record
            result = "sms_failed"
    row.last_status = result.upper()
    session.commit()
    return {"result": result, "client_id": client_id, "known": bool(client)}


def open_callbacks(session: Session) -> list[dict[str, Any]]:
    """Callers AR has not dealt with yet, newest call first."""
    rows = session.scalars(
        select(CallbackLog).where(CallbackLog.done_at.is_(None)).order_by(CallbackLog.last_call_at.desc())
    )
    return [
        {
            "phone": r.phone,
            "client_id": r.client_id,
            "client_name": r.client_name,
            "calls": r.call_count,
            "last_call_at": r.last_call_at.isoformat() if r.last_call_at else None,
            "texted": bool(r.last_sms_at),
            "status": r.last_status,
        }  # fmt: skip
        for r in rows
    ]


def mark_done(session: Session, phone: str, *, who: str) -> bool:
    """AR has called the client back (or dealt with it another way). Sends nothing."""
    row = session.get(CallbackLog, phone_key(phone))
    if row is None:
        return False
    row.done_at, row.done_by = datetime.now(UTC), who
    session.commit()
    return True
