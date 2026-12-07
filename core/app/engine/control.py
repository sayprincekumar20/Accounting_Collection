"""Kill switch state of the reminder engine: kill_all, kill_voice and one pause per channel.

State lives in engine_controls. If it cannot be read, callers must treat everything as blocked (see engine.guard)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import audit
from app.models import EngineControl
from app.outbound import CHANNELS

KEYS = {"kill_all", "kill_voice", *(f"pause.{c}" for c in CHANNELS)}


class ControlUnreadable(RuntimeError):
    """The kill switch state is missing or cannot be read."""


def kill_state(session: Session) -> dict[str, Any]:
    """{"all": bool, "voice": bool (kill_voice), "paused": {channel: bool}}. Raises ControlUnreadable on a missing row."""
    try:
        rows = {r.key: r.value for r in session.scalars(select(EngineControl))}
    except SQLAlchemyError as exc:
        raise ControlUnreadable(str(exc)[:200]) from exc
    missing = KEYS - rows.keys()
    if missing:
        raise ControlUnreadable(f"missing control rows: {sorted(missing)}")

    def on(key: str) -> bool:
        value = rows[key]
        return isinstance(value, dict) and value.get("on") is True

    return {
        "all": on("kill_all"),
        "voice": on("kill_voice"),
        "paused": {c: on(f"pause.{c}") for c in sorted(CHANNELS)},
    }


def set_control(session: Session, *, key: str, on: bool, reason: str, actor: str) -> None:
    if key not in KEYS:
        raise ValueError(f"unknown control: {key}")
    reason = reason.strip()
    if not 1 <= len(reason) <= 300:
        raise ValueError("a reason of 1 to 300 characters is required")
    row = session.get(EngineControl, key)
    if row is None:
        row = EngineControl(key=key, value={})
        session.add(row)
    row.value = {"on": on}
    row.updated_by = actor[:80]
    audit.record(
        session,
        actor=actor,
        action="engine.control",
        subject_type="engine_control",
        subject_id=key,
        detail={"key": key, "on": on, "reason": reason},
    )
    session.commit()
