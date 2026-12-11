"""Grace (the voice agent) lives at the voice provider. This is what the provider calls on the backend: live tools
during a call and the end-of-call report. Nothing here places a call; the only send is the statement email the caller
asks for, and it goes through the outbound lock."""

import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.cycle import manila_today
from app.engine.voice_rules import is_retryable
from app.models import ClientFlag, Escalation, Promise
from app.services import context as svc

log = logging.getLogger(__name__)
REASONS = {"payment_promise", "investigation_hold", "client_unavailable", "business_closed_pending_review"}
WINDOW_DAYS = 10
CLOSED_WINDOW_DAYS = 30  # a closed business may reopen later: AR reviews it, so the date may be further out
CLOSED = "business_closed_pending_review"


def tool_call(body: dict[str, Any]) -> dict[str, Any]:
    """{toolCallId, args} of the first tool call in the provider's request."""
    msg = body.get("message") or {}
    call = ((msg.get("toolCallList") or msg.get("toolCalls") or [{}]) or [{}])[0]
    args = (call.get("function") or {}).get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    return {"toolCallId": call.get("id", ""), "args": args or {}}


def result(tool_call_id: str, text: str) -> dict[str, Any]:
    return {"results": [{"toolCallId": tool_call_id, "result": text}]}


def spoken(d: date) -> str:
    return d.strftime("%A, %B ") + str(d.day)


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)
NOT_SENT = (
    "The statement could not be sent right now. Tell the customer our accounts team will send it, "
    "then call notify_ar_team."
)


def send_statement_tool(
    session: Session,
    *,
    client_id: str,
    tc: dict[str, Any],
    load: Callable[[str], tuple[str, bytes] | None],
    send: Callable[[str, str, bytes], Any],
) -> dict[str, Any]:
    """Grace's 'send statement by email': the client's latest statement PDF as a file, to the address the caller
    confirmed out loud. Any failure (no statement, outbound locked, provider error) hands over to the AR team."""
    tid = tc["toolCallId"]
    email = str(tc["args"].get("confirmed_email") or "").strip().lower()
    if not EMAIL.match(email):
        return result(tid, "That email address is not clear. Ask the customer to spell it once more, slowly.")
    try:
        file = load(client_id)
        if file is None:
            return result(tid, NOT_SENT)
        send(email, file[0], file[1])
    except Exception:  # noqa: BLE001 - locked outbound, provider errors: the caller is told AR will send it
        log.warning("voice send-statement failed for one client", exc_info=True)
        return result(tid, NOT_SENT)
    return result(tid, f"The statement was emailed to {email}. Tell the customer it has been sent.")


def record_promise_tool(
    session: Session, *, client_id: str, tc: dict[str, Any], client_name: str = ""
) -> dict[str, Any]:
    """Same rules as the n8n tool: a real date from today to 10 days ahead; otherwise tell Grace what to do instead."""
    args, tid = tc["args"], tc["toolCallId"]
    try:
        day = date.fromisoformat(str(args.get("promise_date", ""))[:10])
    except ValueError:
        return result(
            tid,
            "That date could not be validated. Call notify_ar_team and do not tell the client it was recorded.",
        )
    today = date.fromisoformat(manila_today())
    if day < today:
        return result(tid, "That date is in the past, likely misheard. Ask the client to confirm the date once more, or call "
                           "notify_ar_team if still unclear. Do not say the date was recorded.")  # fmt: skip
    closed = args.get("reason") == CLOSED
    if day > today + timedelta(days=CLOSED_WINDOW_DAYS if closed else WINDOW_DAYS):
        return result(tid, "That date is more than 10 days out and cannot be logged. Tell the client the accounts team will "
                           "review this request, then call notify_ar_team. Do not say the date was recorded.")  # fmt: skip
    reason = args.get("reason") if args.get("reason") in REASONS else "payment_promise"
    svc.add_promise(
        session, actor="voice", client_id=client_id, promise_date=day, reason=reason, channel="voice"
    )
    if closed:  # AR must know, and everything the client said is kept with the case
        svc.escalate(session, actor="voice", client_id=client_id, client_name=client_name, channel="voice",
                     reason="Business closed: needs AR review",
                     summary=f"The client said the business is closed. Date given: {day.isoformat()} "
                             f"(kept as a business-closed promise for AR review).")  # fmt: skip
    return result(tid, f"SAVED: payment date {spoken(day)} is recorded. Do NOT ask the client to confirm it again. In ONE short "
                       f"sentence, in the SAME language the client is using (English, Taglish or Tagalog), say it is noted (for "
                       f'example "Noted po, {spoken(day)}."). Then continue with ENDING: ask if there is anything else, unless '
                       f"they already said there is nothing else, in which case call end_call now without saying goodbye yourself.")  # fmt: skip


def notify_tool(session: Session, *, client_id: str, client_name: str, tc: dict[str, Any]) -> dict[str, Any]:
    a = tc["args"]
    summary = str(a.get("cliq_message") or a.get("summary") or "").strip()
    reason = str(a.get("reason") or summary or "Call: needs the AR team")[:300]  # AR sees Grace's own words
    ref = svc.escalate(session, actor="voice", client_id=client_id, client_name=client_name, channel="voice",
                       reason=reason, summary=summary or reason)  # fmt: skip
    return result(
        tc["toolCallId"],
        f"The accounts team has been notified (reference {ref}). Tell the client they will follow up.",
    )


def flag_tool(
    session: Session, *, client_id: str, tc: dict[str, Any], client_name: str = ""
) -> dict[str, Any]:
    note = str(tc["args"].get("flag_note") or "").strip()
    if not note:
        return result(tc["toolCallId"], "No note was given, nothing was saved.")
    session.add(ClientFlag(client_id=client_id, note=note[:1000]))
    session.commit()
    if svc.mentions_closed(note):  # a closed business always goes to AR, with the note kept in the case
        svc.escalate(session, actor="voice", client_id=client_id, client_name=client_name, channel="voice",
                     reason="Business closed: needs AR review", summary=note[:1000])  # fmt: skip
    return result(tc["toolCallId"], "Noted.")


CLASSIFY_PROMPT = (
    "You review the transcript of a collections phone call made by an AI agent called Grace (Rare Global Food, a meat and "
    "food supplier in the Philippines) to a customer. The customer may speak English, Tagalog or Taglish. The transcript is "
    "speech-to-text, so words can be misspelled. Decide whether the human accounts receivable (AR) team must follow up on "
    "something this call left open. needs_ar is true when: the customer asked for a document or copy (statement, invoice, "
    "delivery receipt, PO, receipt) or for information Grace could not give; the customer disputes an amount or says they "
    "already paid or paid part; the customer asks for a callback or a real person; the customer gives a collection, releasing "
    "or counter schedule; the business is closed or the contact changed; or Grace told the customer that the accounts team "
    "will check, verify, send or call back. needs_ar is false when the only outcome is a payment date that was already saved, "
    "when there was no real conversation, or when nothing is left for AR. Reply with JSON only: "
    '{"needs_ar": true or false, "summary": "one or two English sentences for AR: what the customer asked or said and what '
    'AR should do. Include invoice numbers if mentioned. Empty string if needs_ar is false."}'
)


def classify_followup(model: Any, transcript: str, promise_recorded: bool) -> tuple[bool, str]:
    from langchain_core.messages import HumanMessage, SystemMessage

    user = f"A payment date was already saved during this call: {'yes' if promise_recorded else 'no'}\n\nTRANSCRIPT:\n{transcript[:6000]}"
    try:
        text = str(model.invoke([SystemMessage(content=CLASSIFY_PROMPT), HumanMessage(content=user)]).content)
        data = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except Exception:
        return False, ""
    summary = str(data.get("summary") or "").strip()[:500]
    return (data.get("needs_ar") is True and bool(summary)), summary


def end_of_call(session: Session, *, model: Any, body: dict[str, Any]) -> dict[str, Any]:
    msg = body.get("message") or {}
    if msg.get("type") != "end-of-call-report":
        return {"result": "ignored", "why": "not an end-of-call report"}
    call = msg.get("call") or {}
    vars_ = (call.get("assistantOverrides") or {}).get("variableValues") or {}
    client_id = str(vars_.get("client_id") or "")
    if not client_id:
        return {"result": "ignored", "why": "no client on this call"}
    name = str(vars_.get("client_name") or (call.get("customer") or {}).get("name") or "")
    transcript, summary, ended = (
        str(msg.get("transcript") or ""),
        str(msg.get("summary") or ""),
        str(msg.get("endedReason") or ""),
    )
    started = _when(msg.get("startedAt") or call.get("startedAt") or call.get("createdAt"))
    since = started - timedelta(minutes=1)
    promised = (
        session.scalar(select(Promise.id).where(Promise.client_id == client_id, Promise.created_at >= since))
        is not None
    )
    escalated = (
        session.scalar(
            select(Escalation.id).where(Escalation.client_id == client_id, Escalation.created_at >= since)
        )
        is not None
    )
    body_text = (summary or transcript or "(no transcript available)") + (
        f"\n[Call ended: {ended}]" if ended else ""
    )
    svc.add_message(session, actor="voice", client_id=client_id,
                    data={"channel": "voice", "direction": "in", "subject": "Call transcript", "body": body_text,
                          "external_id": f"vapi-{call.get('id') or started.isoformat()}", "occurred_at": started,
                          "source": "live", "author": "grace"})  # fmt: skip
    safety = False
    talked = "user:" in transcript.lower() or "customer:" in transcript.lower()
    # A call nobody answered (no answer, busy, voicemail...) is a call follow-up for AR, never an escalation, even when a
    # voicemail greeting put words in the transcript.
    unanswered = is_retryable(ended, transcript)
    if not escalated and not unanswered and talked and len(transcript) > 150 and model is not None:
        needs, why = classify_followup(model, transcript, promised)
        if needs:
            svc.add_escalation(session, actor="voice", client_id=client_id, client_name=name, channel="voice",
                               reason=f"Call follow-up (auto-detected): {why}", summary=why)  # fmt: skip
            safety = True
    return {
        "result": "logged",
        "promise_recorded": promised,
        "notified_ar": escalated or safety,
        "safety_escalation": safety,
        "engine": _engine_report(session, str(call.get("id") or ""), ended, transcript),
    }


def _engine_report(session: Session, call_id: str, ended: str, transcript: str) -> str | None:
    """Tells the reminder engine how the call it placed ended (second call, not reached). Only in shadow or core mode."""
    from app.config import get_settings
    from app.engine.voice import apply_call_report
    from app.models import FeatureSwitch

    switch = session.get(FeatureSwitch, "wave4.reminders")
    if not call_id or (switch.mode if switch else "n8n") not in ("shadow", "core"):
        return None
    return apply_call_report(
        session,
        get_settings(),
        call_id=call_id,
        ended_reason=ended,
        transcript=transcript,
        now=datetime.now(UTC),
    )


def _when(value: Any) -> datetime:
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except ValueError:
        return datetime.now(UTC)
