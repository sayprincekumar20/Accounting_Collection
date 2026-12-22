"""Sync status for the Finance Hub's Purchases > Sync status page (read only)."""

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.models import MODULES, Event, SyncRun, SyncState
from app.security import require_service
from app.sync.specs import SPECS

router = APIRouter(prefix="/v1/purchases", tags=["sync"], dependencies=[Depends(require_service)])


def iso(v: Any) -> str | None:
    return v.isoformat() if v else None


@router.get("/sync/status")
def sync_status(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    states = {s.module: s for s in session.scalars(select(SyncState))}
    counts = record_counts(session, settings.zoho_org_id)
    modules = []
    for m in MODULES:
        s = states.get(m)
        cur = (s.sweep_cursor or {}) if s else {}
        modules.append(
            {
                "module": m,
                "import_status": s.import_status if s else "pending",
                "import_next_page": int((s.import_cursor or {}).get("page", 0)) or None if s else None,
                "records": counts.get(m, (0, 0))[0],
                "deleted_in_zoho": counts.get(m, (0, 0))[1],
                "last_modified_seen": iso(s.last_modified_seen) if s else None,
                "last_pull_at": iso(s.last_pull_at) if s else None,
                "last_weekly_check_at": iso(s.last_weekly_check_at) if s else None,
                "stopped_run": {"kind": cur.get("kind"), "next_page": cur.get("page")}
                if cur.get("kind")
                else None,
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
        "webhooks_today": webhooks_today(session),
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


def record_counts(session: Session, org: str) -> dict[str, tuple[int, int]]:
    """Live counts per module: (records shown in the Finance Hub, records marked deleted in Zoho)."""
    out = {}
    for m, spec in SPECS.items():
        model = spec.model
        live, gone = session.execute(
            select(
                func.count().filter(model.deleted_in_zoho.is_(False)),
                func.count().filter(model.deleted_in_zoho.is_(True)),
            ).where(model.zoho_org_id == org)
        ).one()
        out[m] = (int(live), int(gone))
    return out


MANILA_DAY = "date_trunc('day', now() at time zone 'Asia/Manila') at time zone 'Asia/Manila'"


def webhooks_today(session: Session) -> dict[str, Any]:
    """Today's webhooks (Manila day): received, saved as Zoho sent them, read from Zoho, waiting, failed."""
    start = text(MANILA_DAY)
    received = session.scalar(select(func.count()).where(Event.received_at >= start)) or 0
    source = Event.payload["source"].astext.label("source")
    by_source = dict(
        session.execute(
            select(source, func.count())
            .where(Event.processed_at >= start, Event.status == "done")
            .group_by(text("source"))
        ).all()
    )
    return {
        "received": int(received),
        "saved_from_webhook": int(by_source.get("webhook", 0)),
        "read_from_zoho": int(by_source.get("zoho", 0) + by_source.get(None, 0)),
        "waiting": int(session.scalar(select(func.count()).where(Event.status == "received")) or 0),
        "failed": int(session.scalar(select(func.count()).where(Event.status == "failed")) or 0),
        "last_received_at": iso(session.scalar(select(func.max(Event.received_at)))),
    }
