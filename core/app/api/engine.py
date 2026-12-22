"""Reminder engine: status (is anything allowed to send, what ran last) and the global kill switch."""

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.engine.composer import compose, statement_filename
from app.engine.control import ControlUnreadable, kill_state, set_control
from app.engine.delivery import apply_receipt
from app.engine.queue_builder import build_cycle
from app.engine.queue_refresh import refresh_after_approval
from app.engine.readiness import check_readiness
from app.engine.voice import ProviderCaller, apply_call_report, call_again
from app.engine.weekly import COLUMNS, weekly_rows
from app.models import (
    EngineAlert,
    EngineCycle,
    EngineRun,
    EngineSchedule,
    FeatureSwitch,
    ReminderAttempt,
    ReminderEvent,
    ReminderQueue,
)
from app.outbound import CHANNELS
from app.security import acting_user, require_service

router = APIRouter(prefix="/v1/engine", tags=["engine"], dependencies=[Depends(require_service)])
Key = Literal["all", "voice", "sms", "viber", "whatsapp", "email"]


class KillSwitch(BaseModel):
    key: Key
    on: bool
    reason: str


def _kill_view(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "all": state["all"],
        "voice": state["voice"],
        "paused": [c for c in sorted(CHANNELS) if state["paused"][c]],
    }


@router.get("/status")
def status(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    blocked_by: list[str] = []
    if not settings.outbound_enabled:
        blocked_by.append("OUTBOUND_LOCKED")
    kill: dict[str, Any] | None
    try:
        kill = _kill_view(kill_state(session))
        if kill["all"]:
            blocked_by.append("KILL_ALL")
    except ControlUnreadable:
        kill = None
        blocked_by.append("STATE_UNREADABLE")
    switch = session.get(FeatureSwitch, "wave4.reminders")
    last = dict(
        session.execute(select(EngineRun.job, func.max(EngineRun.started_at)).group_by(EngineRun.job)).all()
    )
    jobs = [r.job for r in session.scalars(select(EngineSchedule).order_by(EngineSchedule.job))]
    return {
        "mode": switch.mode if switch else "missing",
        "outbound_enabled": settings.outbound_enabled,
        "kill": kill,
        "blocked": bool(blocked_by),
        "blocked_by": blocked_by,
        "scheduler": {
            "enabled": settings.engine_scheduler_enabled,
            "last_runs": {j: (last[j].isoformat() if last.get(j) else None) for j in jobs},
        },
    }


@router.post("/kill-switch")
def kill_switch(
    body: KillSwitch, actor: str = Depends(acting_user), session: Session = Depends(get_session)
) -> dict[str, Any]:
    key = {"all": "kill_all", "voice": "kill_voice"}.get(body.key, f"pause.{body.key}")
    try:
        set_control(session, key=key, on=body.on, reason=body.reason, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "kill": _kill_view(kill_state(session))}


class BuildBody(BaseModel):
    dry_run: bool = True


def _mode(session: Session) -> str:
    switch = session.get(FeatureSwitch, "wave4.reminders")
    return switch.mode if switch else "missing"


@router.post("/cycles/build")
def build(
    body: BuildBody, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Builds this cycle's queue. Never sends. A real build needs the engine in shadow or core mode."""
    mode = _mode(session)
    if not body.dry_run and mode not in ("shadow", "core"):
        raise HTTPException(status_code=409, detail=f"engine is in '{mode}' mode: only a dry run is allowed")
    out = build_cycle(session, settings, datetime.now(UTC), shadow=mode != "core", dry_run=body.dry_run)
    out.pop("companies")
    return out


class RefreshBody(BaseModel):
    client_ids: list[str] = Field(min_length=1, max_length=500)


@router.post("/queue/refresh")
def refresh_queue(
    body: RefreshBody, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Called right after an approval is saved: the queue is brought up to date now. Never sends."""
    return refresh_after_approval(session, settings, body.client_ids)


@router.get("/queue")
def queue(
    status: str | None = None,
    kind: str | None = None,
    q: str | None = None,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    cycle = session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()).limit(1))
    if cycle is None:
        return {"cycle": None, "rows": []}
    stmt = (
        select(ReminderQueue)
        .where(ReminderQueue.cycle_id == cycle.id, ReminderQueue.manual.is_(False))
        .order_by(ReminderQueue.priority)
    )
    if status:
        stmt = stmt.where(ReminderQueue.status == status.upper())
    if kind:
        stmt = stmt.where(ReminderQueue.kind == kind.upper())
    needle = (q or "").strip().lower()
    rows = []
    for r in session.scalars(stmt):
        snap = r.invoice_snapshot or {}
        payer = snap.get("payer") or r.parent_key or ""
        if needle and needle not in f"{payer} {r.group_key} {r.contact_number or ''}".lower():
            continue
        rows.append(
            {
                "id": r.id, "group_key": r.group_key, "payer": payer, "kind": r.kind, "channel": r.channel,
                "status": r.status, "reason_code": r.reason_code, "reason": r.reason, "shadow": r.shadow,
                "contact_number": r.contact_number, "contact_email": r.contact_email,
                "invoice_count": len(snap.get("invoices", [])), "overdue_total": r.overdue_total,
                "attempts": r.attempts,
            }
        )  # fmt: skip
    return {"cycle": {"id": cycle.id, "start_at": cycle.start_at.isoformat()}, "rows": rows}


@router.get("/plan")
def plan(session: Session = Depends(get_session)) -> dict[str, Any]:
    """This week's contact plan: for each day Monday to Friday, the approved clients due that day (their preferred day or
    Wednesday to Friday) with what happened to their text and call so far. Read-only."""
    cycle = session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()).limit(1))
    if cycle is None:
        return {"week_start": None, "days": [], "no_day_left": []}
    monday = cycle.start_at.astimezone(ZoneInfo("Asia/Manila")).date()
    days: dict[str, dict[str, Any]] = {
        (monday + timedelta(days=i)).isoformat(): {"date": (monday + timedelta(days=i)).isoformat(), "texts": 0,
                                                   "calls": 0, "clients": {}}
        for i in range(5)
    }  # fmt: skip
    no_day: dict[str, dict[str, Any]] = {}
    for r in session.scalars(
        select(ReminderQueue)
        .where(ReminderQueue.cycle_id == cycle.id, ReminderQueue.manual.is_(False))
        .order_by(ReminderQueue.priority)
    ):
        if r.status == "STALE" or not r.planned_by:
            continue
        payer = str((r.invoice_snapshot or {}).get("payer") or r.parent_key or r.group_key)
        if r.planned_day is None:
            no_day.setdefault(r.group_key, {"client": payer, "group_key": r.group_key})
            continue
        day = days.get(r.planned_day.isoformat())
        if day is None:
            continue
        entry = day["clients"].setdefault(
            r.group_key,
            {"client": payer, "group_key": r.group_key, "planned_by": r.planned_by, "text": "", "call": ""},
        )
        if r.kind == "CALL":
            day["calls"] += 1
            entry["call"] = r.status
        else:
            day["texts"] += 1
            entry["text"] = r.status
    return {
        "week_start": monday.isoformat(),
        "days": [{**d, "clients": list(d["clients"].values())} for d in days.values()],
        "no_day_left": list(no_day.values()),
    }


@router.get("/contacts-to-fix")
def contacts_to_fix(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    out = build_cycle(session, settings, datetime.now(UTC), shadow=True, dry_run=True)
    return {"items": out["fix"]}


@router.get("/queue/{queue_id}/preview")
def preview(queue_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Exactly what this row would say and how its statement file would be named. Sends nothing."""
    row = session.get(ReminderQueue, queue_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no such queue row")
    snap = row.invoice_snapshot or {}
    text = compose(row.channel, snap) if row.kind == "TEXT" and row.channel and snap.get("invoices") else None
    branches = sorted({str(i.get("customer_name") or "") for i in snap.get("invoices", [])})
    today = datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
    return {
        "id": row.id, "kind": row.kind, "channel": row.channel, "text": text,
        "chars": len(text) if text else 0,
        "statement_filename": statement_filename(snap.get("payer") or "", branches, today) if snap else None,
    }  # fmt: skip


@router.get("/queue/{queue_id}/log")
def row_log(queue_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The complete story of one row: every event (with its reason) and every send attempt."""
    if session.get(ReminderQueue, queue_id) is None:
        raise HTTPException(status_code=404, detail="no such queue row")
    events = session.scalars(
        select(ReminderEvent).where(ReminderEvent.queue_id == queue_id).order_by(ReminderEvent.id)
    )
    attempts = session.scalars(
        select(ReminderAttempt).where(ReminderAttempt.queue_id == queue_id).order_by(ReminderAttempt.id)
    )
    return {
        "events": [
            {"at": e.at.isoformat() if e.at else None, "event": e.event, "reason_code": e.reason_code, "detail": e.detail, "actor": e.actor}
            for e in events
        ],
        "attempts": [
            {
                "channel": a.channel, "provider": a.provider, "outcome": a.outcome, "provider_message_id": a.provider_message_id,
                "http_status": a.http_status, "error_code": a.error_code, "error_text": a.error_text, "dry_run": a.dry_run,
                "at": a.started_at.isoformat() if a.started_at else None, "retry_at": a.retry_at.isoformat() if a.retry_at else None,
            }
            for a in attempts
        ],
    }  # fmt: skip


class Receipt(BaseModel):
    provider_message_id: str
    status: Literal["delivered", "failed"]
    reason: str | None = None


@router.post("/receipts")
def receipt(
    body: Receipt, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """A delivery receipt (already translated from the provider's format). Provider webhooks are not pointed here before cutover."""
    return {
        "result": apply_receipt(
            session, settings, body.provider_message_id, body.status, datetime.now(UTC), body.reason
        )
    }


@router.get("/call-not-reached")
def call_not_reached(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Clients Grace could not reach this cycle: AR decides to press Call again or to call by hand."""
    cycle = session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()).limit(1))
    if cycle is None:
        return {"items": []}
    rows = session.scalars(
        select(ReminderQueue)
        .where(
            ReminderQueue.cycle_id == cycle.id,
            ReminderQueue.kind == "CALL",
            ReminderQueue.status == "CALL_NOT_REACHED",
            ReminderQueue.manual.is_(False),
        )
        .order_by(ReminderQueue.priority)
    )
    return {
        "items": [
            {"id": r.id, "payer": (r.invoice_snapshot or {}).get("payer"), "contact_number": r.contact_number,
             "reason_code": r.reason_code, "reason": r.reason, "attempts": r.attempts}
            for r in rows
        ]
    }  # fmt: skip


@router.post("/queue/{queue_id}/call-again")
def call_again_endpoint(
    queue_id: int,
    actor: str = Depends(acting_user),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """One call now for a client Grace could not reach. Needs a named person; dry-run for shadow rows."""
    caller = ProviderCaller() if _mode(session) == "core" else None
    result = call_again(session, settings, queue_id, actor=actor, now=datetime.now(UTC), real_caller=caller)
    if result == "NOT_FOUND":
        raise HTTPException(status_code=404, detail="no such call row")
    return {"result": result}


class CallReport(BaseModel):
    call_id: str
    ended_reason: str
    transcript: str = ""


@router.post("/call-reports")
def call_report(
    body: CallReport, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """The end of a call, already translated from the provider's format (the Vapi webhook calls the same function)."""
    return {
        "result": apply_call_report(
            session,
            settings,
            call_id=body.call_id,
            ended_reason=body.ended_reason,
            transcript=body.transcript,
            now=datetime.now(UTC),
        )
    }


@router.get("/alerts")
def list_alerts(
    status: Literal["open", "resolved"] = "open", session: Session = Depends(get_session)
) -> dict[str, Any]:
    """What needs a person: health problems, close-out lists, broken promises, silent clients. Dashboard only."""
    rank = {"urgent": 0, "warning": 1, "info": 2}
    rows = session.scalars(
        select(EngineAlert).where(EngineAlert.status == status).order_by(EngineAlert.last_seen.desc())
    ).all()
    rows = sorted(rows, key=lambda a: rank[a.severity])
    return {
        "items": [
            {
                "id": a.id, "key": a.key, "severity": a.severity, "category": a.category, "title": a.title,
                "detail": a.detail, "affected": a.affected, "suggested_fix": a.suggested_fix,
                "first_seen": a.first_seen.isoformat() if a.first_seen else None,
                "last_seen": a.last_seen.isoformat() if a.last_seen else None, "occurrences": a.occurrences,
                "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
                "resolved_by": a.resolved_by or "",
            }
            for a in rows
        ]
    }  # fmt: skip


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: int, session: Session = Depends(get_session), actor: str = Depends(acting_user)
) -> dict[str, Any]:
    row = session.get(EngineAlert, alert_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no such alert")
    row.status, row.resolved_at, row.resolved_by = "resolved", datetime.now(UTC), actor[:80]
    session.commit()
    return {"id": row.id, "status": row.status}


def _report(session: Session, cycle_id: int | None) -> tuple[EngineCycle, list[dict[str, Any]]]:
    cycle = (
        session.get(EngineCycle, cycle_id)
        if cycle_id is not None
        else session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()))
    )
    if cycle is None:
        raise HTTPException(status_code=404, detail="no such cycle")
    return cycle, weekly_rows(session, cycle.id)


@router.get("/reports/weekly")
def weekly_report(cycle_id: int | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    cycle, rows = _report(session, cycle_id)
    return {
        "cycle": {"id": cycle.id, "start_at": cycle.start_at.isoformat(), "status": cycle.status},
        "columns": COLUMNS,
        "rows": rows,
    }


@router.get("/reports/weekly.csv")
def weekly_report_csv(cycle_id: int | None = None, session: Session = Depends(get_session)) -> Response:
    cycle, rows = _report(session, cycle_id)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        buf.getvalue(), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="AR Report - cycle {cycle.id}.csv"'},
    )  # fmt: skip


@router.get("/readiness")
def readiness(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Automatic go-live checks plus the manual list. It switches nothing: the go is the owner's."""
    return check_readiness(session, settings, datetime.now(UTC))
