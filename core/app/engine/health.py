"""Health checks over the engine's own data (read-only). Findings become dashboard alerts and clear themselves.

Provider probes (SMS phone, Twilio, Vapi credit) are passed in as (name, callable) pairs; none are wired until cutover,
when they need the provider credentials."""

import logging
from collections.abc import Callable, Collection, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine.alerts import raise_alert, resolve_missing
from app.engine.control import ControlUnreadable, kill_state
from app.models import EngineControl, EngineRun, ReminderAttempt, ReminderEvent, ReminderQueue

log = logging.getLogger("engine.health")
Finding = dict[str, str]
Probe = tuple[str, Callable[[datetime], list[Finding]]]
CRITICAL_JOBS = {"text_release", "voice_pump", "quota_release"}
INTERNAL_CHECKS = (
    "Send failures",
    "Engine jobs",
    "Stuck queue",
    "Kill switch",
)  # names run_checks gives its own checks


def _f(key: str, severity: str, title: str, detail: str, affected: str = "", fix: str = "") -> Finding:
    return {
        "key": key,
        "severity": severity,
        "title": title,
        "detail": detail,
        "affected": affected,
        "fix": fix,
    }


def _failures(session: Session, now: datetime) -> list[Finding]:
    since = now - timedelta(hours=24)
    out: list[Finding] = []
    attempts = session.scalars(
        select(ReminderAttempt).where(
            ReminderAttempt.outcome == "FAILED",
            ReminderAttempt.dry_run.is_(False),
            ReminderAttempt.started_at >= since,
        )
    ).all()
    funds = [a for a in attempts if "insufficient funds" in (a.error_text or "").lower()]
    if funds:
        out.append(
            _f("viber_credit", "urgent", "Viber credit empty",
               f"{len(funds)} send(s) failed with 'Insufficient funds' in the last 24 hours (they fall back to SMS).",
               f"{len(funds)} sends", "Top up the Viber balance.")
        )  # fmt: skip
    if len(attempts) >= 5:
        by: dict[str, int] = {}
        for a in attempts:
            by[a.channel] = by.get(a.channel, 0) + 1
        out.append(
            _f("send_failures", "warning", "Many failed sends",
               f"{len(attempts)} failed sends in the last 24 hours: " + ", ".join(f"{k} x{v}" for k, v in sorted(by.items())),
               f"{len(attempts)} failures", "Open the Reminders log and read the error messages.")
        )  # fmt: skip
    return out


def _jobs(session: Session, now: datetime) -> list[Finding]:
    runs = session.scalars(
        select(EngineRun).where(EngineRun.ok.is_(False), EngineRun.started_at >= now - timedelta(hours=3))
    )
    by: dict[str, list[EngineRun]] = {}
    for r in runs:
        by.setdefault(r.job, []).append(r)
    return [
        _f(f"job_failing:{job}", "urgent" if job in CRITICAL_JOBS and len(rs) >= 2 else "warning",
           f"Engine job failing: {job}", f"{len(rs)} failed run(s) in the last 3 hours. Last error: {(rs[-1].error or '')[:200]}",
           "", "Check the Engine page and the service log.")
        for job, rs in sorted(by.items())
    ]  # fmt: skip


def _stuck(session: Session, now: datetime) -> list[Finding]:
    out: list[Finding] = []
    n = session.scalar(
        select(func.count())
        .select_from(ReminderQueue)
        .where(ReminderQueue.status == "PROCESSING", ReminderQueue.claimed_at < now - timedelta(minutes=30))
    )
    if n:
        out.append(
            _f("stuck_processing", "warning", "Messages stuck in sending",
               f"{n} row(s) have been in PROCESSING for more than 30 minutes (outcome unknown).", f"{n} rows",
               "Check the provider before anything is resent.")
        )  # fmt: skip
    today = now.astimezone(ZoneInfo("Asia/Manila")).replace(hour=0, minute=0, second=0, microsecond=0)
    old = session.scalars(
        select(ReminderQueue).where(ReminderQueue.status == "WAITING_QUOTA", ReminderQueue.manual.is_(False))
    ).all()
    stale = 0
    for r in old:
        since = session.scalar(
            select(func.min(ReminderEvent.at)).where(
                ReminderEvent.queue_id == r.id, ReminderEvent.reason_code == "WAITING_QUOTA"
            )
        )
        if since is not None and since < today:
            stale += 1
    if stale:
        out.append(
            _f("waiting_quota", "warning", "Queue stuck waiting for the daily limit",
               f"{stale} row(s) have waited for quota since an earlier day.", f"{stale} rows",
               "Check the daily channel limits and the quota release job.")
        )  # fmt: skip
    return out


def _kill(session: Session) -> list[Finding]:
    try:
        st = kill_state(session)
    except ControlUnreadable as exc:
        return [
            _f(
                "kill_unreadable",
                "urgent",
                "Kill switch cannot be read",
                str(exc),
                "",
                "Sending is blocked until it is fixed.",
            )
        ]
    on = [k for k in ("all", "voice") if st[k]] + [f"pause.{c}" for c, v in st["paused"].items() if v]
    if on:
        return [
            _f(
                "kill_switch",
                "info",
                "A kill switch is ON",
                "Switched on: " + ", ".join(on) + ". Nothing is sent on these.",
            )
        ]
    return []


DAILY_STATE = "health.daily_checks"  # engine_controls row: the Manila day the daily checks last ran, and what they found
DAILY_CHECKS_VERSION = 2  # raise when a daily check changes, so the deploy runs it again the same day


def run_checks(
    session: Session, now: datetime, probes: Sequence[Probe] = (), daily: Collection[str] = ()
) -> dict[str, Any]:
    """Probes named in `daily` run once per Manila day; their alerts stay open until the next day's check clears them."""
    findings: list[Finding] = []
    internal: list[Probe] = [
        ("Send failures", lambda n: _failures(session, n)),
        ("Engine jobs", lambda n: _jobs(session, n)),
        ("Stuck queue", lambda n: _stuck(session, n)),
        ("Kill switch", lambda n: _kill(session)),
    ]
    probes = [*internal, *probes]
    today = now.astimezone(ZoneInfo("Asia/Manila")).date().isoformat()
    state = session.get(EngineControl, DAILY_STATE)
    last = state.value or {} if state is not None else {}
    due = last.get("day") != today or last.get("version") != DAILY_CHECKS_VERSION
    daily_keys: set[str] = set()
    ran_daily = False
    for name, probe in probes:
        if name in daily:
            if not due:
                continue
            ran_daily = True
        try:
            found = probe(now)
        except Exception as exc:  # a probe that cannot run is itself worth a warning
            log.warning("health probe %s failed", name, exc_info=True)
            found = [
                _f(
                    f"probe_failed:{name}",
                    "warning",
                    f"{name} could not be checked",
                    f"{type(exc).__name__}: {exc}"[:300],
                )
            ]
        findings.extend(found)
        if name in daily:
            daily_keys.update(f["key"] for f in found)
    if ran_daily:
        if state is None:
            state = EngineControl(key=DAILY_STATE, value={}, updated_by="engine")
            session.add(state)
        state.value = {"day": today, "version": DAILY_CHECKS_VERSION, "keys": sorted(daily_keys)}
    elif state is not None:
        daily_keys = set((state.value or {}).get("keys") or [])
    for f in findings:
        raise_alert(
            session, key=f["key"], severity=f["severity"], category="health", title=f["title"],
            detail=f["detail"], affected=f.get("affected", ""), fix=f.get("fix", ""),
        )  # fmt: skip
    resolved = resolve_missing(session, "health", {f["key"] for f in findings} | daily_keys)
    session.commit()
    return {"findings": len(findings), "resolved": resolved}
