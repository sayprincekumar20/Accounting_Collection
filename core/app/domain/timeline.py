"""One client's conversation: every message, reminder, call, AI draft, promise and escalation of its company, in time order,
with who wrote it and its status now. Matched by company key, never by phone digits or name. Read-only."""

import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.groups import company_key
from app.models import (
    ClientMessage,
    EngineCycle,
    Escalation,
    Promise,
    ReminderAttempt,
    ReminderEvent,
    ReminderQueue,
    ReplyDraft,
    Statement,
)

# Reminder wording used by the reminder engine and, before it, by n8n (imported history carries no author).
_REMINDER = re.compile(
    r"^\s*(overdue balance reminder|hi\b.{0,80}\boverdue\b|good day\b.{0,120}\boverdue\b)", re.I | re.S
)
# Rows of the escalations table that are not escalations (same rules as the dashboard's Escalations module):
# the automatic "Not reached by phone" alert after Grace's call and retry, and workflow / system notices.
_NOT_REACHED = re.compile(r"^\s*not reached by phone", re.I)
_SYSTEM_REASON = re.compile(
    r"^\s*(workflow failed|\[system\]|system( alert| error)?:|automation error|integration error)", re.I
)


def is_not_reached(reason: str | None) -> bool:
    return bool(_NOT_REACHED.match(reason or ""))


def is_system_notice(channel: str | None, client_id: str | None, reason: str | None) -> bool:
    return (
        (channel or "").strip().upper().startswith("SYSTEM")
        or (client_id or "").strip().upper().startswith("SYSTEM")
        or bool(_SYSTEM_REASON.match(reason or ""))
    )


HOLDS = {"investigation_hold", "client_unavailable", "business_closed_pending_review"}
ANSWERS = {"ai", "ar", "reminder"}  # an outgoing message that answers a waiting client
_SEND_STATUS = {"SENT": "sent", "DELIVERED": "delivered", "UNKNOWN": "sent", "FAILED": "failed"}
_DRAFT_STATUS = {"draft": "waiting", "approved": "waiting", "sent": "sent", "rejected": "dismissed",
                 "suppressed": "held"}  # fmt: skip
STATES = ("waiting", "escalated", "drafts", "promised", "failed", "followup")
ACTIVE_ESCALATION = ("open", "in_progress", "waiting_customer")
FOLLOWUP_TEXT = "Grace tried calling this customer twice, but there was no answer. You can try contacting the customer manually."


def author_of(m: ClientMessage) -> str:
    """Who wrote a stored message: as recorded, else worked out (older rows)."""
    if m.author:
        return m.author
    if m.direction == "in":
        return "grace" if m.channel == "voice" else "client"
    if m.source == "ar":
        return "ar"
    return "reminder" if _REMINDER.search(m.body or "") else "ai"


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _event(
    at: datetime, kind: str, channel: str, author: str, text: str, status: str, ref: str, **detail: Any
):
    return {"at": at, "kind": kind, "channel": (channel or "").lower(), "author": author, "text": text,
            "status": status, "ref": ref, "detail": detail}  # fmt: skip


def _message_event(m: ClientMessage) -> dict[str, Any]:
    who = author_of(m)
    kind = "call" if m.channel == "voice" else ("client" if who == "client" else who)
    status = "received" if m.direction == "in" else (m.delivery_status or "sent")
    extra = {"error": _not_delivered(m.channel, m.delivery_error)} if status == "failed" else {}
    return _event(m.occurred_at, kind, m.channel, who, m.body or "", status, f"m{m.id}", subject=m.subject or "",
                  sent_by=m.sent_by or "", client_id=m.client_id, thread_id=m.thread_id or "", **extra)  # fmt: skip


# What the common WhatsApp (Twilio) codes mean, in words the AR team can act on.
_WA_CODES = {
    "63012": "WhatsApp refused it (63012). Check the WhatsApp Business account (payment, restrictions) with Twilio.",
    "63016": "Outside the 24-hour window: only the approved template can be sent (63016).",
    "63024": "This number has no WhatsApp account (63024).",
    "63032": "The template is not approved for this number (63032).",
    "63049": "WhatsApp held back this template message (63049).",
    "63019": "WhatsApp could not download the attachment (63019).",
}


def _not_delivered(channel: str, code: str) -> str:
    if channel == "whatsapp" and code in _WA_CODES:
        return "Not delivered: " + _WA_CODES[code]
    name = {"whatsapp": "WhatsApp", "sms": "SMS", "viber": "Viber", "email": "Email"}.get(channel, channel)
    return f"Not delivered: {name} error {code or 'unknown'}"


_CALL_STATUS = {
    "CALLING": "calling",
    "LOCKED": "answered",
    "CALL_NOT_REACHED": "not_reached",
    "FAILED": "failed",
}


def _manual_event(att: ReminderAttempt, q: ReminderQueue, version: int | None) -> dict[str, Any]:
    """A manual contact as AR's own entry: who, which invoices, the PDF, and what happened to it."""
    snap = q.invoice_snapshot or {}
    numbers = [str(i.get("number")) for i in snap.get("invoices", [])]
    total = float(snap.get("total") or 0)
    if att.channel == "voice":
        text = f"Manual call with Grace for {', '.join(numbers)} (PHP {total:,.2f})"
        status = _CALL_STATUS.get(q.status, "failed" if att.outcome == "FAILED" else "calling")
    else:
        text = att.message_text or ""
        status = "delivered" if q.status == "DELIVERED" else _SEND_STATUS.get(att.outcome, "failed")
        if q.status == "FAILED":
            status = "failed"
    return _event(
        att.finished_at or att.started_at, "ar", att.channel, "ar", text, status, f"a{att.id}",
        sent_by=q.requested_by or "", manual=True, invoices=numbers, total=total, statement_version=version,
        statement_id=q.statement_id, error=att.error_text or (q.reason if q.status == "FAILED" else "") or "",
        client_id=q.group_key,
    )  # fmt: skip


def _load(session: Session, keys: set[str] | None) -> dict[str, list[dict[str, Any]]]:
    """All events, grouped by company key (only the given keys when set)."""
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    names: dict[str, str] = {}

    def want(k: str) -> bool:
        return keys is None or k in keys

    def where(model: Any) -> Any:
        stmt = select(model)
        return stmt.where(model.company_key.in_(keys)) if keys is not None else stmt

    for m in session.scalars(where(ClientMessage)):
        if m.source == "reminder":  # the thread note of a reminder email: the send itself is already shown
            continue
        by[m.company_key].append(_message_event(m))
    for d in session.scalars(where(ReplyDraft)):
        if d.status == "sent":  # the answer itself is already shown as the AI's message
            continue
        by[d.company_key].append(
            _event(
                d.created_at,
                "ai_draft",
                d.channel,
                "ai",
                d.reply_text,
                _DRAFT_STATUS.get(d.status, d.status),
                f"d{d.id}",
                draft_id=d.id,
                summary=d.summary,
                reviewed_by=d.reviewed_by,
            )  # fmt: skip
        )
    for p in session.scalars(where(Promise)):
        hold = p.reason in HOLDS
        status = "hold" if hold and p.status == "open" else p.status
        by[p.company_key].append(
            _event(
                p.created_at,
                "promise",
                p.channel,
                "grace" if p.channel == "voice" else "ai",
                f"{'On hold, verifying' if hold else 'Promise to pay'} by {p.promise_date.isoformat()}",
                status,
                f"p{p.id}",
                promise_date=p.promise_date.isoformat(),
                reason=p.reason,
            )  # fmt: skip
        )
    for e in session.scalars(where(Escalation)):
        if is_system_notice(e.channel, e.client_id, e.reason):
            continue  # a workflow / automation notice, not part of a client's conversation
        names.setdefault(e.company_key, e.client_name)
        alert = is_not_reached(e.reason)
        by[e.company_key].append(
            _event(
                e.created_at,
                "alert" if alert else "escalation",
                e.channel,
                "system" if alert else ("grace" if e.channel == "voice" else "ai"),
                e.reason,
                e.status,
                e.ref,
                summary=e.summary,
                ar_note=e.ar_note,
                handled_by=e.assigned_to,
                resolved_at=_iso(e.resolved_at),
            )  # fmt: skip
        )
    rows = session.execute(
        select(ReminderAttempt, ReminderQueue, Statement.version)
        .join(ReminderQueue, ReminderQueue.id == ReminderAttempt.queue_id)
        .outerjoin(Statement, Statement.id == ReminderQueue.statement_id)
        .where(
            ReminderAttempt.dry_run.is_(False),
            (ReminderAttempt.channel != "voice") | ReminderQueue.manual.is_(True),
        )
    )
    for att, q, version in rows:
        key = company_key(q.group_key)
        if q.manual:  # AR's manual text or call from Clients -> Contact
            if want(key):
                by[key].append(_manual_event(att, q, version))
            continue
        if not want(key) or att.outcome not in _SEND_STATUS:
            continue
        payer = str((q.invoice_snapshot or {}).get("payer") or "")
        if payer:
            names.setdefault(key, payer)
        by[key].append(
            _event(
                att.finished_at or att.started_at,
                "reminder",
                att.channel,
                "reminder",
                att.message_text or "",
                _SEND_STATUS[att.outcome],
                f"a{att.id}",
                statement_version=version,
                error=att.error_text or "",
                client_id=q.group_key,
            )  # fmt: skip
        )
    _load_followups(session, by, want)
    for k in by:
        by[k].sort(key=lambda ev: (ev["at"], ev["ref"]))
        _retire_overtaken_drafts(by[k])
        if k in names:
            by[k][0]["detail"].setdefault("client_name", names[k])
    return by


def _retire_overtaken_drafts(events: list[dict[str, Any]]) -> None:
    """A draft still waiting after the AI or AR has since answered on its channel is no longer anything to review: it is
    shown with the held-back drafts (hidden unless asked for) and not counted as an AI draft to review."""
    answered: set[str] = set()
    for e in reversed(events):
        if e["kind"] in ("ai", "ar") and e["status"] in ("sent", "delivered"):
            answered.add(e["channel"])
        elif e["kind"] == "ai_draft" and e["status"] == "waiting" and e["channel"] in answered:
            e["status"] = "held"


def _load_followups(session: Session, by: dict[str, list[dict[str, Any]]], want: Any) -> None:
    """Calls Grace could not get through (the call and the retry unanswered): a call follow-up for AR, not an escalation.
    Only the latest cycle's can still be open; one is done once AR logs a call or the client is reached by phone."""
    latest = session.scalar(select(EngineCycle.id).order_by(EngineCycle.start_at.desc()).limit(1))
    queues = list(
        session.scalars(
            select(ReminderQueue).where(
                ReminderQueue.kind == "CALL",
                ReminderQueue.status == "CALL_NOT_REACHED",
                ReminderQueue.manual.is_(False),
            )
        )
    )
    for q in queues:
        key = company_key(q.group_key)
        if not want(key):
            continue
        attempts = list(
            session.scalars(
                select(ReminderAttempt)
                .where(ReminderAttempt.queue_id == q.id, ReminderAttempt.channel == "voice")
                .order_by(ReminderAttempt.started_at)
            )
        )
        if not attempts:
            continue
        done = session.scalar(
            select(ReminderEvent.id).where(
                ReminderEvent.queue_id == q.id, ReminderEvent.event == "FOLLOWUP_DONE"
            )
        )  # AR closed it with Done (Prince, 16 Dec)
        at = attempts[-1].finished_at or attempts[-1].started_at
        by[key].append(
            _event(
                at,
                "followup",
                "voice",
                "system",
                FOLLOWUP_TEXT,
                "done" if done else "open" if q.cycle_id == latest else "closed",
                f"f{q.id}",
                queue_id=q.id,
                client_id=q.group_key,
                contact_number=q.contact_number or "",
                attempts=[
                    {
                        "at": _iso(a.started_at),
                        "outcome": a.outcome or "",
                        "why": a.error_code or a.error_text or "",
                    }
                    for a in attempts
                ],
            )  # fmt: skip
        )


def _call_followup(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The open call follow-up, unless AR or Grace has talked to the client by phone since."""
    open_ = next((e for e in reversed(events) if e["kind"] == "followup" and e["status"] == "open"), None)
    if open_ is None:
        return None
    reached = any(
        e["at"] > open_["at"] and (e["kind"] == "call" or (e["kind"] == "ar" and e["channel"] == "voice"))
        for e in events
    )
    if reached:
        open_["status"] = "done"
        return None
    d = open_["detail"]
    return {"queue_id": d["queue_id"], "since": _iso(open_["at"]), "attempts": d["attempts"],
            "contact_number": d["contact_number"]}  # fmt: skip


def _now(events: list[dict[str, Any]]) -> dict[str, Any]:
    promises = [e for e in events if e["kind"] == "promise"]
    active = next((e for e in reversed(promises) if e["status"] == "open"), None)
    waiting = None
    for e in events:
        if e["kind"] == "client":
            waiting = waiting or e["at"]
        elif e["author"] in ANSWERS and e["status"] in ("sent", "delivered"):
            waiting = None
    failed = next((e for e in reversed(events) if e["status"] == "failed"), None)
    return {
        "active_promise": {"date": active["detail"]["promise_date"], "channel": active["channel"]}
        if active
        else None,
        "holds": sum(1 for e in promises if e["status"] == "hold"),
        "open_escalations": sum(
            1 for e in events if e["kind"] == "escalation" and e["status"] in ACTIVE_ESCALATION
        ),
        "call_followup": _call_followup(events),
        "drafts_waiting": sum(1 for e in events if e["kind"] == "ai_draft" and e["status"] == "waiting"),
        "waiting_since": _iso(waiting),
        "last_failed_send": _iso(failed["at"]) if failed else None,
    }


def _out(e: dict[str, Any]) -> dict[str, Any]:
    return {**e, "at": _iso(e["at"])}


def build_timeline(
    session: Session, client_id: str, *, channel: str | None = None, limit: int = 500
) -> dict[str, Any]:
    key = company_key(client_id)
    events = _load(session, {key}).get(key, [])
    now = _now(events)
    shown = [e for e in events if not channel or e["channel"] == channel.lower()]
    return {
        "client_id": client_id,
        "company_key": key,
        "events": [_out(e) for e in shown[-limit:]],
        "now": now,
    }


def conversations(
    session: Session, *, state: str | None = None, channel: str | None = None, q: str = ""
) -> dict[str, Any]:
    """One row per company that has a conversation, newest activity first (longest waiting first for 'waiting')."""
    items = []
    events_of = _load(session, None)
    want_channel = (channel or "").lower()
    for key, events in events_of.items():
        talk = [
            e
            for e in events
            if e["kind"] in ("client", "ai", "ar", "reminder", "call", "ai_draft", "followup")
        ]
        if (
            want_channel
        ):  # a channel tab lists every client with a message on that channel, and shows that message
            talk = [e for e in talk if e["channel"] == want_channel]
        if not talk:
            continue
        now = _now(events)
        last = talk[-1]
        client_id = next(
            (e["detail"].get("client_id") for e in reversed(events) if e["detail"].get("client_id")), key
        )
        name = events[0]["detail"].get("client_name") or str(client_id).split("___")[0]
        items.append({"company_key": key, "client_id": client_id, "client_name": name, "last": _out(last), **now,
                      "last_at": last["at"], "match": ""})  # fmt: skip
    flags = {
        "followup": lambda i: i["call_followup"] is not None,
        "waiting": lambda i: i["waiting_since"] is not None,
        "escalated": lambda i: i["open_escalations"] > 0,
        "drafts": lambda i: i["drafts_waiting"] > 0,
        "promised": lambda i: i["active_promise"] is not None,
        "failed": lambda i: i["last_failed_send"] is not None,
    }
    counts = {s: sum(1 for i in items if flags[s](i)) for s in STATES}
    shown = [i for i in items if not state or flags[state](i)]
    if q:
        shown = [i for i in shown if _match(i, events_of[i["company_key"]], q.lower()) is not None]
    if state == "waiting":
        shown.sort(key=lambda i: i["waiting_since"])
    else:
        shown.sort(key=lambda i: i["last_at"], reverse=True)
    for i in shown:
        i.pop("last_at")
    return {"items": shown, "counts": counts}


def _match(item: dict[str, Any], events: list[dict[str, Any]], q: str) -> str | None:
    """None when nothing matches; "" when the client's name or id does; else a short snippet of the newest message
    whose text or subject has the words (sets item["match"])."""
    if q in f"{item['client_name']} {item['client_id']}".lower():
        return ""
    for e in reversed(events):
        text = f"{e['detail'].get('subject') or ''} {e['text']}"
        at = text.lower().find(q)
        if at >= 0:
            start = max(0, at - 40)
            snippet = " ".join(text[start : at + len(q) + 60].split())
            item["match"] = ("…" if start else "") + snippet
            return item["match"]
    return None
