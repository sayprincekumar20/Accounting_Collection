"""Reminder engine: status (is anything allowed to send, what ran last) and the global kill switch."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.engine.control import ControlUnreadable, kill_state, set_control
from app.models import EngineRun, EngineSchedule, FeatureSwitch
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
