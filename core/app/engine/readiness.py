"""Is the engine ready for the owner to review a go-live? Read-only: it never switches anything.

The automatic checks are necessary, not sufficient. Switching `wave4.reminders` to core and unlocking outbound is always the
owner's explicit decision (explicit_go_required), after the manual items below are confirmed."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.control import ControlUnreadable, kill_state
from app.models import EngineAlert, EngineCycle, EngineRun, EngineSchedule, FeatureSwitch, ReminderQueue

NEEDED_CLEAN_CYCLES = 2
BAD_ROW_STATUSES = ("PROCESSING", "UNKNOWN", "FAILED")
REQUIRED_JOBS = (
    "text_release", "quota_release", "voice_pump", "close_out", "health_check",
    "bounce_watch", "promise_recheck", "silence_watch", "weekly_report",
)  # fmt: skip

MANUAL = [
    "AR reviewed the shadow comparison differences (GET /v1/engine/shadow-compare) and accepted each one.",
    "The real Vapi caller and file sending for Viber, WhatsApp and email are built and each tested to a test number.",
    "Provider receipts and the Vapi end-of-call webhook are translated and pointed at the backend (with the owner's OK).",
    "Provider health probes (SMS phone, Twilio balance, Vapi credit) are wired, and the Gmail token for bounces is set.",
    "Job times (text_release, quota_release, voice_pump, close_out, weekly_report) confirmed, including the 19:15 close-out.",
    "ENGINE_SCHEDULER_ENABLED is true on the production backend and only one backend instance runs the scheduler.",
    "Secrets that were pasted or hard-coded in n8n are rotated; the dashboard and backend use the new ones.",
    "At the moment of the switch the matching n8n reminder, voice and close-out workflows are paused so nobody is contacted twice.",
    "Outbound is unlocked last, after everything above, by the owner.",
]


def _check(cid: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"id": cid, "ok": ok, "detail": detail}


def _cycle_problems(session: Session, cycle: EngineCycle) -> list[str]:
    problems = []
    bad = session.scalars(
        select(ReminderQueue.status).where(
            ReminderQueue.cycle_id == cycle.id,
            ReminderQueue.status.in_(BAD_ROW_STATUSES),
            ReminderQueue.manual.is_(False),
        )
    ).all()
    if bad:
        problems.append(f"{len(bad)} row(s) in {', '.join(sorted(set(bad)))}")
    failed = session.scalars(
        select(EngineRun.id).where(
            EngineRun.ok.is_(False),
            EngineRun.started_at >= cycle.start_at,
            EngineRun.started_at <= cycle.closed_at,
        )
    ).all()
    if failed:
        problems.append(f"{len(failed)} failed job run(s)")
    return problems


def check_readiness(session: Session, settings: Settings, now: datetime) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    switch = session.get(FeatureSwitch, "wave4.reminders")
    mode = switch.mode if switch else "missing"
    checks.append(_check("mode", mode in ("shadow", "core"), f"wave4.reminders is '{mode}'"))

    latest = session.scalars(
        select(EngineCycle)
        .where(EngineCycle.closed_at.is_not(None))
        .order_by(EngineCycle.start_at.desc())
        .limit(NEEDED_CLEAN_CYCLES)
    ).all()
    notes, clean = [], 0
    for cyc in latest:
        problems = _cycle_problems(session, cyc)
        clean += not problems
        if problems:
            notes.append(f"cycle {cyc.id}: " + "; ".join(problems))
    detail = f"{clean} of {NEEDED_CLEAN_CYCLES} latest closed cycles are clean" + (
        f" ({' | '.join(notes)})" if notes else ""
    )
    checks.append(_check("clean_cycles", clean >= NEEDED_CLEAN_CYCLES, detail))

    urgent = session.scalars(
        select(EngineAlert.title).where(
            EngineAlert.status == "open", EngineAlert.severity == "urgent", EngineAlert.category == "health"
        )
    ).all()
    checks.append(
        _check(
            "no_urgent_alerts",
            not urgent,
            "no urgent health alert is open" if not urgent else "open: " + "; ".join(urgent),
        )
    )

    try:
        st = kill_state(session)
        on = [k for k in ("all", "voice") if st[k]] + [f"pause.{c}" for c, v in st["paused"].items() if v]
        checks.append(
            _check(
                "kill_switch_off", not on, "all kill switches are off" if not on else "on: " + ", ".join(on)
            )
        )
    except ControlUnreadable as exc:
        checks.append(_check("kill_switch_off", False, f"unreadable: {exc}"))

    enabled = {r.job for r in session.scalars(select(EngineSchedule).where(EngineSchedule.enabled.is_(True)))}
    off = [j for j in REQUIRED_JOBS if j not in enabled]
    checks.append(
        _check(
            "jobs_enabled",
            not off,
            "all engine jobs are switched on" if not off else "switched off: " + ", ".join(off),
        )
    )

    checks.append(
        _check(
            "outbound_locked",
            not settings.outbound_enabled,
            "outbound is still locked"
            if not settings.outbound_enabled
            else "outbound is already unlocked: it must stay locked until the owner says go",
        )
    )
    return {
        "ready_for_review": all(c["ok"] for c in checks),
        "explicit_go_required": True,
        "checks": checks,
        "manual": MANUAL,
    }
