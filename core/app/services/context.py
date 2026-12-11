"""Storing what clients said, what they promised and what needed a person. Never writes to Zoho or sends anything."""

import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.domain.approvals import company_key
from app.domain.cycle import cycle_start
from app.models import ClientMessage, Escalation, Promise

BODY_MAX = 8000


def add_message(session: Session, *, actor: str, client_id: str, data: dict[str, Any]) -> tuple[int, bool]:
    """Returns (id, duplicate). The same channel + external_id is stored once."""
    channel = data["channel"]
    external_id = data.get("external_id") or None
    if external_id:
        existing = session.scalar(
            select(ClientMessage).where(
                ClientMessage.channel == channel, ClientMessage.external_id == external_id
            )
        )
        if existing:
            return existing.id, True
    when = data.get("occurred_at") or datetime.now(UTC)
    row = ClientMessage(
        client_id=client_id,
        company_key=company_key(client_id),
        channel=channel,
        direction=data["direction"],
        subject=(data.get("subject") or "")[:500],
        body=(data.get("body") or "")[:BODY_MAX],
        external_id=external_id,
        occurred_at=when,
        cycle_start=cycle_start(when),
        invoice_numbers=list(data.get("invoice_numbers") or []),
        thread_id=str(data.get("thread_id") or "")[:200],
        source=data.get("source") or "live",
        author=data.get("author") or None,
        sent_by=str(data.get("sent_by") or "")[:80],
    )
    session.add(row)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="context.message",
        subject_type="client",
        subject_id=client_id,
        detail={"channel": channel, "direction": row.direction, "id": row.id},
    )
    session.commit()
    return row.id, False


def add_promise(
    session: Session, *, actor: str, client_id: str, promise_date: date, reason: str, channel: str
) -> int:
    row = Promise(
        client_id=client_id,
        company_key=company_key(client_id),
        promise_date=promise_date,
        reason=reason,
        channel=channel,
        status="open",
    )
    session.add(row)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="context.promise",
        subject_type="client",
        subject_id=client_id,
        detail={"promise_date": promise_date.isoformat(), "reason": reason},
    )
    session.commit()
    return row.id


CLOSED = re.compile(r"\b(closed|closing down|close down|out of business|sarado|nagsara|shut down)\b", re.I)


def mentions_closed(text: str) -> bool:
    return bool(CLOSED.search(text or ""))


ACTIVE = ("open", "in_progress", "waiting_customer")


def escalate(
    session: Session, *, actor: str, client_id: str, client_name: str, channel: str, reason: str, summary: str
) -> str:
    """One case per client issue: while the company has an unresolved escalation this cycle, anything new (any channel) is
    added to it, so the same issue raised by email and then by Viber is one case for AR. A case waiting for the customer
    goes back to open when the customer writes. Otherwise a new case is opened."""
    key = company_key(client_id)
    cur = session.scalar(
        select(Escalation)
        .where(
            Escalation.company_key == key,
            Escalation.status.in_(ACTIVE),
            Escalation.created_at >= cycle_start(),
        )
        .order_by(Escalation.id.desc())
    )
    if cur is None:
        return add_escalation(
            session, actor=actor, client_id=client_id, client_name=client_name, channel=channel, reason=reason,
            summary=summary,
        )  # fmt: skip
    text = summary or reason
    if text and text not in cur.summary:
        tag = f"[{channel.upper()}] " if channel and channel.lower() != (cur.channel or "").lower() else ""
        cur.summary = f"{cur.summary}\n{tag}{text}".strip()[:8000]
    if cur.status == "waiting_customer":
        cur.status = "open"
    audit.record(session, actor=actor, action="context.escalation", subject_type="client", subject_id=client_id,
                 detail={"ref": cur.ref, "merged": True, "channel": channel})  # fmt: skip
    session.commit()
    return cur.ref


def add_escalation(
    session: Session, *, actor: str, client_id: str, client_name: str, channel: str, reason: str, summary: str
) -> str:
    now = datetime.now(UTC)
    ref = f"{company_key(client_id)[:30]}-{now:%Y%m%d-%H%M%S}"
    n = 1
    while session.scalar(select(Escalation.id).where(Escalation.ref == ref)):
        n += 1
        ref = f"{company_key(client_id)[:30]}-{now:%Y%m%d-%H%M%S}-{n}"
    session.add(
        Escalation(
            ref=ref,
            client_id=client_id,
            company_key=company_key(client_id),
            client_name=client_name,
            channel=channel,
            reason=reason[:300],
            summary=summary[:8000],
            status="open",
            assigned_to="",
        )
    )
    audit.record(
        session,
        actor=actor,
        action="context.escalation",
        subject_type="client",
        subject_id=client_id,
        detail={"ref": ref, "reason": reason[:300]},
    )
    session.commit()
    return ref


def update_escalation(
    session: Session, *, actor: str, ref: str, status: str | None, assigned_to: str | None
) -> bool:
    row = session.scalar(select(Escalation).where(Escalation.ref == ref))
    if row is None:
        return False
    if status:
        row.status = status
        row.resolved_at = datetime.now(UTC) if status == "resolved" else None
        row.resolved_by = actor[:120] if status == "resolved" else ""
    if assigned_to is not None:
        row.assigned_to = assigned_to
    audit.record(
        session,
        actor=actor,
        action="context.escalation_update",
        subject_type="escalation",
        subject_id=ref,
        detail={"status": status, "assigned_to": assigned_to},
    )
    session.commit()
    return True
