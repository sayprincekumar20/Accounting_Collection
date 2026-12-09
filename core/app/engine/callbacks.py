"""A customer calls back the outbound-only number. The caller hears a short notice, gets ONE thank-you SMS per 6 hours,
and the AR team sees a dashboard alert. Nobody is called back and no Cliq message is posted. While outbound is locked the
caller is still recorded and AR still sees the alert; only the SMS is held back."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.alerts import raise_alert
from app.intake.channels import client_by_phone, phone_key
from app.models import CallbackLog
from app.outbound import OutboundDisabled

SMS_GAP = timedelta(hours=6)
NOTICE = (
    "Hello, and thank you for calling Rare Global Food Trading Corp. This number is only used for outgoing calls, "
    "so we are unable to take your call here. We are sending you a text message right now, and a member of our "
    "team will get back to you soon. Thank you, and have a good day!"
)
SMS_TEXT = (
    "Thank you for contacting Rare Global Food Trading Corp. Our accounts team will contact you soon. "
    "This line is outgoing-only; feel free to reply to this text. Have a good day!"
)


def notice_assistant() -> dict[str, Any]:
    """The answer to Vapi's assistant-request: speak the notice and hang up."""
    return {
        "assistant": {
            "name": "RGF Outbound Line Notice",
            "firstMessage": NOTICE,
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
                        "outgoing-only and cannot take messages. If the caller says anything, say once: We are sending "
                        "you a text message now. Thank you, and have a good day! Then end the call.",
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
        return {"result": "ignored"}
    client = client_by_phone(clients, phone)
    client_id, name = (client["client_id"], client["client_name"]) if client else ("", "")
    row = session.get(CallbackLog, phone) or CallbackLog(phone=phone, call_count=0, sms_count=0)
    session.add(row)
    due = row.last_sms_at is None or now - row.last_sms_at >= SMS_GAP
    row.client_id, row.client_name, row.last_call_at, row.last_call_id = client_id, name, now, call_id
    row.call_count = (row.call_count or 0) + 1
    if dry_run:
        result = "dry_run"
    elif not due:
        result = "sms_suppressed"
    else:
        try:
            send("sms", {"phone": phone}, SMS_TEXT)
            row.last_sms_at, row.sms_count, result = now, (row.sms_count or 0) + 1, "sms_sent"
        except OutboundDisabled:
            result = "sms_locked"
        except Exception:  # a failed text must not lose the call record or the alert
            result = "sms_failed"
    row.last_status = result.upper()
    who = name or "an unknown number"
    raise_alert(
        session,
        key=f"callback:{phone}",
        severity="warning",
        category="callback",
        title=f"Callback to the outbound line from {who}",
        detail=(
            f"Caller +{phone}. "
            + (
                f"Matched client {name}. "
                if client
                else "Not found in AR clients (treated as AR by default). "
            )
            + f"Calls so far: {row.call_count}. Thank-you SMS: {result.replace('_', ' ')}."
        ),
        affected=f"+{phone}",
        fix="Please follow up with this customer.",
    )
    session.commit()
    return {"result": result, "client_id": client_id}
