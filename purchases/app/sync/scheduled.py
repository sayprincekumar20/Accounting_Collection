"""The two scheduled runs (SCHEDULE_ENABLED), on top of the webhooks. Both read Zoho Books only, as `routine` budget.

- **Nightly catch-up** (every night, NIGHTLY_HOUR Manila time): catches what a missed webhook did not bring.
  Vendors and recurring profiles: their whole list. Dated documents: newest first, only back to CATCHUP_DAYS ago.
  A record already stored at the same version costs no detail call, so a quiet night is a few list calls per module.
- **Weekly check** (WEEKLY_DAY, same hours): every module, including the reference lists (accounts, items, ...).
  Saves what changed and marks records that are no longer in Zoho as `deleted_in_zoho` (dated documents: only those
  dated in the last DELETION_CHECK_DAYS). Nothing is marked unless the whole list was read, and nothing at all when
  more than 10% (at least 20) would go at once: that looks like a Zoho or filter problem, so it is reported instead.

Neither run touches the initial import's checkpoint: each keeps its own (`sweep_cursor`), saved after every page, so a
run stopped by the daily budget continues from that page the next night. Imports by hand leave the last
SCHEDULE_RESERVE of the day's Purchases calls to these runs (`app/gate.py: import_call_cap`), and these runs leave the
last WEBHOOK_RESERVE to webhooks (`sweep_call_cap`).
"""

import datetime as dt
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import SyncRun, SyncState
from app.sync.common import day
from app.sync.importer import _state, records_at, save_page
from app.sync.single import SINGLE_KEY, refresh_record
from app.sync.specs import ALL_ORDER, DOCUMENT_ORDER, SPECS
from app.zoho_books import ZohoBooksClient, ZohoBooksError

log = logging.getLogger(__name__)
MANILA = dt.timezone(dt.timedelta(hours=8))
NIGHTLY_ORDER = ("vendors", *DOCUMENT_ORDER)
WINDOW_HOURS = 4  # the runs start only between NIGHTLY_HOUR and NIGHTLY_HOUR + 4 (Manila)
MAX_MISSING_SHARE = 0.10
MIN_MISSING_GUARD = 20


def dated(module: str) -> bool:
    """Listed newest first by date, so a run can stop at a date."""
    return SPECS[module].params.get("sort_column") == "date"


KEPT_FOR_WEBHOOKS = "Zoho budget: the last of today's Purchases calls are kept for webhooks"
RESUME_DAYS = 8  # a stopped run older than this starts again from page 1


def _resume_point(st: SyncState, kind: str, window_start: dt.date | None, now: dt.datetime) -> dict[str, Any]:
    """The saved checkpoint of a stopped run of the same kind, or a fresh one."""
    cur = st.sweep_cursor or {}
    started = cur.get("started_at")
    if cur.get("kind") == kind and started:
        age = now - dt.datetime.fromisoformat(started)
        if age <= dt.timedelta(days=RESUME_DAYS):
            return {**cur, "resumed": True}
    return {
        "kind": kind,
        "page": 1,
        "window_start": window_start.isoformat() if window_start else None,
        "seen": [],
        "started_at": now.isoformat(),
        "resumed": False,
    }


def sweep(
    session: Session,
    client: ZohoBooksClient,
    module: str,
    org: str,
    actor: str,
    kind: str,
    window_start: dt.date | None,
    mark_deleted: bool,
    call_cap_fn: Callable[[ZohoBooksClient], int | None] | None = None,
) -> dict[str, Any]:
    """One pass over a module's Zoho list (kind 'nightly' or 'weekly'). Never moves the import checkpoint; keeps its
    own (sweep_cursor) after every page, so a run stopped by the daily budget continues there next time."""
    spec = SPECS[module]
    now = dt.datetime.now(dt.UTC)
    run = SyncRun(kind=kind, module=module, status="running")
    session.add(run)
    point = _resume_point(_state(session, module), kind, window_start, now)
    session.commit()
    resumed = point.pop("resumed")
    stop_at = (
        dt.date.fromisoformat(point["window_start"]) if point["window_start"] and dated(module) else None
    )
    keep_seen = mark_deleted
    seen: set[str] = set(point.get("seen") or [])
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    errors: list[dict[str, Any]] = []
    calls_before = client.calls
    complete = False
    try:
        if spec.paged:
            params = {**spec.params, "page": int(point["page"])}
            pages = client.pages(spec.path, spec.list_key, params, "routine")
        else:
            pages = iter([(1, records_at(client.get(spec.path, {**spec.params}, "routine"), spec.list_key))])
        for page, records in pages:
            st = _state(session, module)
            cap = call_cap_fn(client) if call_cap_fn else None
            if cap is not None and client.calls >= cap:
                raise ZohoBooksError(KEPT_FOR_WEBHOOKS)
            seen.update(
                save_page(session, client, spec, records, org, now, "routine", counts, errors, page, st, cap)
            )
            # this page's records and the checkpoint after it, together
            st.sweep_cursor = {**point, "page": page + 1, "seen": sorted(seen) if keep_seen else []}
            session.commit()
            dates = [d for d in (day(r.get("date")) for r in records) if d]
            if stop_at and dates and max(dates) < stop_at:  # newest first: the rest is older than the window
                break
        complete = True
    except ZohoBooksError as exc:
        session.rollback()
        errors.append({"error": str(exc)[:300], "budget": str(exc).startswith("Zoho budget")})

    deleted = 0
    if mark_deleted and complete and not errors:
        try:
            cap = call_cap_fn(client) if call_cap_fn else None
            deleted, problem = _mark_deleted(session, client, module, org, seen, stop_at, resumed, cap)
        except (
            ZohoBooksError
        ) as exc:  # stopped while confirming: the checkpoint stays, it continues next time
            session.rollback()
            complete, problem = False, None
            errors.append({"error": str(exc)[:300], "budget": str(exc).startswith("Zoho budget")})
        if problem:
            errors.append({"error": problem})

    st = _state(session, module)
    st.records_total = session.query(spec.model).filter(spec.model.zoho_org_id == org).count()
    if complete:
        st.last_pull_at = now
        st.sweep_cursor = {}
        if kind == "weekly" and not errors:
            st.last_weekly_check_at = now
    if errors:
        st.last_error = errors[-1]["error"]
    status = (
        "done" if complete and not errors else ("paused" if errors and errors[-1].get("budget") else "failed")
    )
    run = session.get(SyncRun, run.id)
    run.status, run.finished_at = status, dt.datetime.now(dt.UTC)
    run.calls_used = client.calls - calls_before
    run.created, run.updated, run.unchanged, run.deleted = (
        counts["created"],
        counts["updated"],
        counts["unchanged"],
        deleted,
    )
    run.errors = errors[:50]
    audit.record(
        session,
        actor=actor,
        action=f"purchases.{kind}",
        subject_type="module",
        subject_id=module,
        detail={**counts, "deleted": deleted, "status": status, "calls": run.calls_used, "resumed": resumed},
    )
    session.commit()
    return {"module": module, "kind": kind, "status": status, "calls": run.calls_used, "deleted": deleted,
            "resumed": resumed, **counts, "errors": errors[:5]}  # fmt: skip


def _mark_deleted(
    session: Session,
    client: ZohoBooksClient,
    module: str,
    org: str,
    seen: set[str],
    since: dt.date | None,
    resumed: bool,
    cap: int | None = None,
) -> tuple[int, str | None]:
    """Mark stored records that were not in Zoho's list. Each one is first read on its own from Zoho (records can move
    between pages while a list is read, above all across a resumed run): only an answer that it does not exist marks
    it. Settings lists Zoho has no single read for are only marked from a list read in one go."""
    model = SPECS[module].model
    scope = [model.zoho_org_id == org, model.deleted_in_zoho.is_(False), model.zoho_id.is_not(None)]
    if since is not None:
        scope.append(model.date >= since)
    stored = set(session.scalars(select(model.zoho_id).where(*scope)))
    missing = stored - seen
    if not missing:
        return 0, None
    if len(missing) > max(MIN_MISSING_GUARD, int(len(stored) * MAX_MISSING_SHARE)):
        return 0, (
            f"{len(missing)} of {len(stored)} stored records are not in Zoho's list: not marked as deleted "
            "(check by hand)"
        )
    if module in SINGLE_KEY:
        gone = 0
        for zid in sorted(missing):
            if cap is not None and client.calls >= cap:
                raise ZohoBooksError(KEPT_FOR_WEBHOOKS)
            state, _ = refresh_record(session, client, module, zid, org, priority="routine")
            gone += state == "deleted"
            session.commit()
        return gone, None
    if resumed:
        return 0, None  # no single read for this list: a resumed run cannot prove a record is gone
    session.execute(
        update(model)
        .where(*scope, model.zoho_id.in_(missing))
        .values(deleted_in_zoho=True, updated_by="zoho-sync")
    )
    session.commit()
    return len(missing), None


def nightly(session: Session, client: ZohoBooksClient, org: str, actor: str, days: int,
            modules: tuple[str, ...] = NIGHTLY_ORDER, call_cap_fn=None) -> list[dict[str, Any]]:  # fmt: skip
    start = dt.datetime.now(MANILA).date() - dt.timedelta(days=days)
    return _each(session, client, org, actor, "nightly", modules, start, False, call_cap_fn)


def weekly(session: Session, client: ZohoBooksClient, org: str, actor: str, days: int,
           modules: tuple[str, ...] = ALL_ORDER, call_cap_fn=None) -> list[dict[str, Any]]:  # fmt: skip
    start = dt.datetime.now(MANILA).date() - dt.timedelta(days=days)
    return _each(session, client, org, actor, "weekly", modules, start, True, call_cap_fn)


def _each(
    session, client, org, actor, kind, modules, start, mark_deleted, call_cap_fn
) -> list[dict[str, Any]]:
    out = []
    for m in modules:
        r = sweep(session, client, m, org, actor, kind, start, mark_deleted, call_cap_fn)
        out.append(r)
        if r["status"] == "paused":  # the day's routine budget is used up: stop, the next night continues
            break
    return out


def due(
    session: Session, now: dt.datetime, nightly_hour: int, weekly_day: int
) -> tuple[list[str], list[str]]:
    """Which modules are due now: (weekly, nightly). Empty outside the night window."""
    local = now.astimezone(MANILA)
    if not (nightly_hour <= local.hour < nightly_hour + WINDOW_HOURS):
        return [], []
    today = local.date()
    states = {s.module: s for s in session.scalars(select(SyncState))}

    def on(ts: dt.datetime | None) -> dt.date | None:
        return ts.astimezone(MANILA).date() if ts else None

    weekly_due: list[str] = []
    if local.weekday() == weekly_day:
        weekly_due = [
            m for m in ALL_ORDER if on(getattr(states.get(m), "last_weekly_check_at", None)) != today
        ]
    nightly_due = [
        m
        for m in NIGHTLY_ORDER
        if m not in weekly_due and on(getattr(states.get(m), "last_pull_at", None)) != today
    ]
    return weekly_due, nightly_due
