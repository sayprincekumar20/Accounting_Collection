"""Reminder engine: status (is anything allowed to send, what ran last) and the global kill switch."""

from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.engine.composer import compose, statement_filename
from app.engine.control import ControlUnreadable, kill_state, set_control
from app.engine.queue_builder import build_cycle
from app.models import EngineCycle, EngineRun, EngineSchedule, FeatureSwitch, ReminderQueue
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
    return build_cycle(session, settings, datetime.now(UTC), shadow=mode != "core", dry_run=body.dry_run)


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
    stmt = select(ReminderQueue).where(ReminderQueue.cycle_id == cycle.id).order_by(ReminderQueue.priority)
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
