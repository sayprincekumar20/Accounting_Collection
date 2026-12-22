"""Sync status for the Finance Hub's Purchases > Sync status page (read only)."""

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.models import MODULES, Event, SyncRun, SyncState
from app.security import require_service

router = APIRouter(prefix="/v1/purchases", tags=["sync"], dependencies=[Depends(require_service)])


def iso(v: Any) -> str | None:
    return v.isoformat() if v else None


@router.get("/sync/status")
def sync_status(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    states = {s.module: s for s in session.scalars(select(SyncState))}
    modules = []
    for m in MODULES:
        s = states.get(m)
        modules.append(
            {
                "module": m,
                "import_status": s.import_status if s else "pending",
                "records": s.records_total if s else 0,
                "last_modified_seen": iso(s.last_modified_seen) if s else None,
                "last_pull_at": iso(s.last_pull_at) if s else None,
                "last_weekly_check_at": iso(s.last_weekly_check_at) if s else None,
                "last_error": s.last_error if s else None,
            }
        )
    events = dict(session.execute(select(Event.status, func.count()).group_by(Event.status)).all())
    runs = session.scalars(select(SyncRun).order_by(SyncRun.started_at.desc()).limit(20))
    gate: dict[str, Any] = {"configured": bool(settings.zoho_gate_url.strip())}
    if gate["configured"]:
        try:
            from app.gate import get_gate

            gate["scopes"] = [
                {"scope": u.scope, "this_minute": u.minute, "today": u.day, "day_limit": u.day_limit}
                for u in get_gate().usage()
            ]
            gate["reachable"] = True
        except Exception as exc:
            gate.update(reachable=False, error=str(exc)[:200])
    return {
        "schedule": schedule_status(session, settings),
        "modules": modules,
        "events": events,
        "recent_runs": [
            {
                "kind": r.kind,
                "module": r.module,
                "status": r.status,
                "started_at": iso(r.started_at),
                "finished_at": iso(r.finished_at),
                "calls_used": r.calls_used,
                "created": r.created,
                "updated": r.updated,
                "unchanged": r.unchanged,
                "deleted": r.deleted,
                "errors": r.errors,
            }  # fmt: skip
            for r in runs
        ],
        "zoho_gate": gate,
    }


def schedule_status(session: Session, settings: Settings) -> dict[str, Any]:
    """Is the nightly / weekly schedule on, and which modules' latest scheduled run stopped (last 3 days)? The
    Finance Hub shows the stopped ones as a banner on the Purchases pages."""
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=3)
    latest: dict[str, SyncRun] = {}
    for r in session.scalars(
        select(SyncRun)
        .where(SyncRun.kind.in_(("nightly", "weekly")), SyncRun.started_at >= since)
        .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
    ):
        latest.setdefault(r.module or "", r)
    attention = [
        {
            "module": m,
            "kind": r.kind,
            "status": r.status,
            "budget": any(e.get("budget") for e in (r.errors or []) if isinstance(e, dict)),
            "error": next((e.get("error") for e in reversed(r.errors or []) if isinstance(e, dict)), None),
            "at": iso(r.started_at),
        }
        for m, r in latest.items()
        if r.status in ("paused", "failed")
    ]
    return {
        "enabled": settings.schedule_enabled,
        "nightly_hour": settings.nightly_hour,
        "weekly_day": settings.weekly_day,
        "attention": sorted(attention, key=lambda a: a["module"]),
    }
