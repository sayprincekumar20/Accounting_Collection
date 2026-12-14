"""Scheduler entry points for close-out, health, bounces, promise recheck, silence watch and the weekly report.
All start switched off and do nothing while the engine is still on n8n."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engine.alerts import raise_alert
from app.engine.bounces import poll_bounces
from app.engine.closeout import close_cycle
from app.engine.fix_csv import send_weekly_fix_csv
from app.engine.followup import detect_silence
from app.engine.health import INTERNAL_CHECKS, run_checks
from app.engine.promises import recheck_promises
from app.engine.queue_builder import build_cycle
from app.engine.weekly import weekly_rows
from app.intake.gmail import GmailClient
from app.models import EngineCycle, FeatureSwitch
from app.senders.probes import build_probes


def _mode(session: Session) -> str:
    switch = session.get(FeatureSwitch, "wave4.reminders")
    return switch.mode if switch else "missing"


def _guarded(fn):  # type: ignore[no-untyped-def]
    def job(session: Session) -> dict[str, Any]:
        mode = _mode(session)
        if mode not in ("shadow", "core"):
            return {"skipped": f"mode {mode}"}
        return fn(session)

    job.__name__ = fn.__name__
    return job


@_guarded
def queue_build_job(session: Session) -> dict[str, Any]:
    """Keeps this cycle's queue current: an approval made by AR moves its rows to PENDING without anyone pressing build.
    Rows already handled are never touched; shadow mode builds shadow rows, core builds real ones."""
    out = build_cycle(
        session, get_settings(), datetime.now(UTC), shadow=_mode(session) != "core", dry_run=False
    )
    return {k: out[k] for k in ("groups", "rows_created", "rows_updated", "frozen", "by_status")}


@_guarded
def close_out_job(session: Session) -> dict[str, Any]:
    return close_cycle(session, datetime.now(UTC))


EVERY_RUN_CHECKS = {"Telerivet SMS phone"}


@_guarded
def health_check_job(session: Session) -> dict[str, Any]:
    # Only the SMS phone is looked at every run; every other check (providers, failed sends, jobs, stuck rows,
    # kill switch) runs once per Manila day and its alert stays open until the next day's check clears it.
    probes = build_probes(get_settings())
    daily = ({name for name, _ in probes} | set(INTERNAL_CHECKS)) - EVERY_RUN_CHECKS
    return run_checks(session, datetime.now(UTC), probes, daily=daily)


@_guarded
def bounce_watch_job(session: Session) -> dict[str, Any]:
    return poll_bounces(session, GmailClient(get_settings()))


@_guarded
def promise_recheck_job(session: Session) -> dict[str, Any]:
    return recheck_promises(session, get_settings(), datetime.now(UTC))


@_guarded
def silence_watch_job(session: Session) -> dict[str, Any]:
    return detect_silence(session, datetime.now(UTC))


@_guarded
def weekly_report_job(session: Session) -> dict[str, Any]:
    cycle = session.scalar(select(EngineCycle).order_by(EngineCycle.start_at.desc()))
    if cycle is None:
        return {"skipped": "no cycle"}
    rows = weekly_rows(session, cycle.id)
    raise_alert(
        session, key=f"weekly:{cycle.id}", severity="info", category="weekly_report",
        title="Weekly AR report is ready", detail=f"{len(rows)} invoice line(s). Open it from the Engine page.", reopen=False,
    )  # fmt: skip
    session.commit()
    return {"cycle_id": cycle.id, "rows": len(rows)}


@_guarded
def weekly_fix_csv_job(session: Session) -> dict[str, Any]:
    from app.senders.gmail_send import send_email

    settings = get_settings()
    now = datetime.now(UTC)
    items = build_cycle(session, settings, now, shadow=True, dry_run=True)["fix"]
    return send_weekly_fix_csv(session, settings, items, now, send=lambda **kw: send_email(settings, **kw))
