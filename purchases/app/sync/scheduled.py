"""The two scheduled runs (SCHEDULE_ENABLED), on top of the webhooks. Both read Zoho Books only, as `routine` budget.

- **Nightly catch-up** (every night, NIGHTLY_HOUR Manila time): catches what a missed webhook did not bring.
  Vendors and recurring profiles: their whole list. Dated documents: newest first, only back to CATCHUP_DAYS ago.
  A record already stored at the same version costs no detail call, so a quiet night is a few list calls per module.
- **Weekly check** (WEEKLY_DAY, same hours): every module, including the reference lists (accounts, items, ...).
  Saves what changed and marks records that are no longer in Zoho as `deleted_in_zoho` (dated documents: only those
  dated in the last DELETION_CHECK_DAYS). Nothing is marked unless the whole list was read, and nothing at all when
  more than 10% (at least 20) would go at once: that looks like a Zoho or filter problem, so it is reported instead.

Neither run touches the initial import's checkpoint. A used-up daily budget stops the night; the next night continues.
"""

import datetime as dt
import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import SyncRun, SyncState
from app.sync.common import day
from app.sync.importer import _state, records_at, save_page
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


def sweep(
    session: Session,
    client: ZohoBooksClient,
    module: str,
    org: str,
    actor: str,
    kind: str,
    window_start: dt.date | None,
    mark_deleted: bool,
) -> dict[str, Any]:
    """One pass over a module's Zoho list (kind 'nightly' or 'weekly'). Never moves the import checkpoint."""
    spec = SPECS[module]
    now = dt.datetime.now(dt.UTC)
    run = SyncRun(kind=kind, module=module, status="running")
    session.add(run)
    session.commit()
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    calls_before = client.calls
    complete = False
    stop_at = window_start if dated(module) else None
    try:
        if spec.paged:
            pages = client.pages(spec.path, spec.list_key, {**spec.params}, "routine")
        else:
            pages = iter([(1, records_at(client.get(spec.path, {**spec.params}, "routine"), spec.list_key))])
        for page, records in pages:
            st = _state(session, module)
            seen.update(
                save_page(session, client, spec, records, org, now, "routine", counts, errors, page, st)
            )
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
        deleted, problem = _mark_deleted(session, module, org, seen, stop_at)
        if problem:
            errors.append({"error": problem})

    st = _state(session, module)
    st.records_total = session.query(spec.model).filter(spec.model.zoho_org_id == org).count()
    if complete:
        st.last_pull_at = now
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
        detail={**counts, "deleted": deleted, "status": status, "calls": run.calls_used},
    )
    session.commit()
    return {"module": module, "kind": kind, "status": status, "calls": run.calls_used, "deleted": deleted,
            **counts, "errors": errors[:5]}  # fmt: skip


def _mark_deleted(
    session: Session, module: str, org: str, seen: set[str], since: dt.date | None
) -> tuple[int, str | None]:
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
    session.execute(
        update(model)
        .where(*scope, model.zoho_id.in_(missing))
        .values(deleted_in_zoho=True, updated_by="zoho-sync")
    )
    session.commit()
    return len(missing), None


def nightly(session: Session, client: ZohoBooksClient, org: str, actor: str, days: int,
            modules: tuple[str, ...] = NIGHTLY_ORDER) -> list[dict[str, Any]]:  # fmt: skip
    start = dt.datetime.now(MANILA).date() - dt.timedelta(days=days)
    return _each(session, client, org, actor, "nightly", modules, start, mark_deleted=False)


def weekly(session: Session, client: ZohoBooksClient, org: str, actor: str, days: int,
           modules: tuple[str, ...] = ALL_ORDER) -> list[dict[str, Any]]:  # fmt: skip
    start = dt.datetime.now(MANILA).date() - dt.timedelta(days=days)
    return _each(session, client, org, actor, "weekly", modules, start, mark_deleted=True)


def _each(session, client, org, actor, kind, modules, start, mark_deleted) -> list[dict[str, Any]]:
    out = []
    for m in modules:
        r = sweep(session, client, m, org, actor, kind, start, mark_deleted)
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
