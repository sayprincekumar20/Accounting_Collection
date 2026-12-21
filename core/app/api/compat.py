"""Read-only: the old table shapes the Messages page and its badges read. Never writes, never sends."""

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.contacts import build_clients
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.compat_rows import (
    batch_row,
    conversation_row,
    daily_run_row,
    escalation_row,
    message_log_row,
    promise_row,
    retry_attempt_ids,
)
from app.engine.delivery import FALLBACKS
from app.models import (
    ApprovalBatch,
    ClientMessage,
    EmailBounce,
    EngineCounter,
    EngineCycle,
    Escalation,
    N8nRow,
    Promise,
    ReminderAttempt,
    ReminderQueue,
    WeeklyRemark,
)
from app.security import require_service


def _history(session: Session, table: str) -> list[dict[str, Any]]:
    """History kept from before the backend (imported once; empty when nothing was imported)."""
    rows = session.scalars(select(N8nRow).where(N8nRow.table_name == table))
    return [r.data for r in rows]


def _bounce_rows(session: Session) -> list[dict[str, Any]]:
    day = datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
    owner: dict[str, str] = {}
    for c in build_clients(session, get_settings(), day):
        for e in re.split(r"[,;\s]+", str(c.get("email") or "").lower()):
            if "@" in e:
                owner.setdefault(e, str(c["client_id"]))
    out = []
    for b in session.scalars(select(EmailBounce).order_by(EmailBounce.bounced_at.desc()).limit(LIMIT)):
        addr = b.address.strip().lower()
        if addr in owner:
            out.append({"client_id": owner[addr], "address": addr, "reason": b.reason or b.reason_code,
                        "bounced_at": b.bounced_at.isoformat()})  # fmt: skip
    return out


router = APIRouter(prefix="/v1/compat", tags=["compat"], dependencies=[Depends(require_service)])
SWITCH = "wave3.messages"
LIMIT = 20000


@router.get("/tables/{name}")
def table_rows(name: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    if (
        name == "email_bounces"
    ):  # the accounting mailbox's delivery failures, tied to the client whose email bounced
        return {"rows": _bounce_rows(session)}
    if name == "conversations":
        stmt = select(ClientMessage).order_by(ClientMessage.occurred_at.desc(), ClientMessage.id.desc())
        return {"rows": [conversation_row(m) for m in session.scalars(stmt.limit(LIMIT))]}
    if name == "escalations":
        stmt = select(Escalation).order_by(Escalation.created_at.desc(), Escalation.id.desc())
        return {"rows": [escalation_row(e) for e in session.scalars(stmt.limit(LIMIT))]}
    if name == "promise_history":
        stmt = select(Promise).order_by(Promise.created_at.desc(), Promise.id.desc())
        return {"rows": [promise_row(p) for p in session.scalars(stmt.limit(LIMIT))]}
    if name == "message_logs":  # every real send and call of the reminder engine (dry runs are not sends)
        attempts = list(
            session.scalars(
                select(ReminderAttempt).where(ReminderAttempt.dry_run.is_(False)).order_by(ReminderAttempt.id)
            )
        )
        queue = {
            q.id: q
            for q in session.scalars(
                select(ReminderQueue).where(ReminderQueue.id.in_({a.queue_id for a in attempts}))
            )
        }
        retries = retry_attempt_ids(attempts)
        rows = [message_log_row(a, queue[a.queue_id], retry=a.id in retries) for a in attempts]
        old = sorted(
            _history(session, "message_logs"), key=lambda r: str(r.get("timestamp") or ""), reverse=True
        )
        return {"rows": ([r for r in reversed(rows) if r] + old)[:LIMIT]}
    if name == "daily_run_logs":  # one summary per weekly cycle
        out = []
        for cycle in session.scalars(select(EngineCycle).order_by(EngineCycle.start_at.desc()).limit(60)):
            queue_rows = list(
                session.scalars(
                    select(ReminderQueue).where(
                        ReminderQueue.cycle_id == cycle.id, ReminderQueue.manual.is_(False)
                    )
                )
            )
            out.append(daily_run_row(cycle, queue_rows))
        known = {r["run_date"] for r in out}
        return {
            "rows": out + [r for r in _history(session, "daily_run_logs") if r.get("run_date") not in known]
        }
    if name == "approval_batches":  # every approval action (dashboard or AI assistant), newest first
        stmt = select(ApprovalBatch).order_by(ApprovalBatch.approved_at.desc())
        return {"rows": [batch_row(b) for b in session.scalars(stmt.limit(LIMIT))]}
    if name == "weekly_remarks":
        stmt = select(WeeklyRemark).order_by(WeeklyRemark.week.desc(), WeeklyRemark.id)
        return {"rows": [
            {"client_id": w.client_id, "invoice_number": w.invoice_number, "as_of": w.week.isoformat(),
             "remarks": w.remarks}
            for w in session.scalars(stmt.limit(LIMIT))
        ]}  # fmt: skip
    if name == "call_reports":  # the core builds no sheets: only the reports landed from n8n
        return {"rows": _history(session, "call_reports")[:LIMIT]}
    raise HTTPException(status_code=404, detail=f"No compat table '{name}'")


def _first_attempt_channels(session: Session, ids: list[int]) -> dict[int, str]:
    """The channel each row was first tried on: a fallback changes the row's channel, the first attempt keeps it."""
    first: dict[int, str] = {}
    if ids:
        for qid, channel in session.execute(
            select(ReminderAttempt.queue_id, ReminderAttempt.channel)
            .where(ReminderAttempt.queue_id.in_(ids))
            .order_by(ReminderAttempt.id)
        ):
            first.setdefault(qid, channel)
    return first


def _channels(r: ReminderQueue, first: str | None) -> dict[str, str]:
    """Preferred = the channel the row started on. Fallback = the channel now in use after a fallback, with the
    row's status, or else the next channel the engine would switch to if the preferred one fails (STANDBY)."""
    preferred = (first or r.channel or "").lower()
    if r.kind == "TEXT" and r.channel and r.channel.lower() != preferred:
        return {
            "preferred_channel": preferred.upper(),
            "fallback_channel": r.channel.upper(),
            "fallback_status": r.status,
        }
    has_mobile = len(re.sub(r"\D", "", r.contact_number or "")) >= 10
    nxt = next((c for c in FALLBACKS.get(preferred, ()) if has_mobile), "") if r.kind == "TEXT" else ""
    return {
        "preferred_channel": preferred.upper(),
        "fallback_channel": nxt.upper(),
        "fallback_status": "STANDBY" if nxt else "",
    }


@router.get("/queue")
def queue_rows(session: Session = Depends(get_session)) -> dict[str, Any]:
    """This cycle's queue in the shape the Queue page reads (the old n8n 'Reminder Queue' rows). Read-only."""
    cycle = session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()).limit(1))
    if cycle is None:
        return {"queue": []}
    queue = list(
        session.scalars(
            select(ReminderQueue)
            .where(ReminderQueue.cycle_id == cycle.id, ReminderQueue.manual.is_(False))
            .order_by(ReminderQueue.priority)
        )
    )
    first_channel = _first_attempt_channels(session, [r.id for r in queue])
    rows = []
    for r in queue:
        snap = r.invoice_snapshot or {}
        invoices = snap.get("invoices") or []
        dues = sorted(str(i["due_date"]) for i in invoices if i.get("due_date"))
        rows.append(
            {
                "queue_id": str(r.id), "client_id": r.group_key, "old_client_id": r.old_client_id or "",
                "client_name": snap.get("payer") or r.parent_key or r.group_key,
                "contact_person": snap.get("person") or "",
                "kind": r.kind, "queue_status": r.status, **_channels(r, first_channel.get(r.id)),
                "collection_amount": float(snap.get("total") or r.overdue_total or 0),
                "due_date": dues[0] if dues else "",
                "invoice_numbers": ", ".join(str(i.get("number")) for i in invoices),
                "created_date": cycle.start_at.isoformat(),
                "attempted_date": r.claimed_at.isoformat() if r.claimed_at else "",
                "sent_date": r.sent_at.isoformat() if r.sent_at else "",
                "trigger_source": "shadow" if r.shadow else "engine", "requested_by": "engine",
                "reason": r.reason or "",
                "planned_day": r.planned_day.isoformat() if r.planned_day else "", "planned_by": r.planned_by or "",
            }
        )  # fmt: skip
    return {"queue": rows}


@router.get("/counters")
def counter_rows(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Messages and calls sent per channel per Manila day (real sends only), in the Channel Counters shape. Read-only."""
    rows = session.scalars(
        select(EngineCounter)
        .where(EngineCounter.shadow.is_(False))
        .order_by(EngineCounter.day.desc())
        .limit(500)
    )
    return {
        "daily_limit": settings.engine_daily_limit,
        "counters": [
            {
                "channel": c.channel, "date": c.day.isoformat(), "sent_count": c.count,
                "daily_limit": settings.engine_daily_limit, "last_updated": c.day.isoformat(),
            }
            for c in rows
        ]
    }  # fmt: skip
