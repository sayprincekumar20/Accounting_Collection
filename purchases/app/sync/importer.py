"""Initial import of one module from Zoho Books: resumable and idempotent.

- Page by page (200 records). After each page the records and the checkpoint (next page) are committed together, so a
  restart continues from the last saved page and never saves a page twice.
- Each record is saved with `upsert` (unique on organisation + Zoho id, newer-wins), so running it again only updates
  what changed.
- Runs as `routine` budget: stops cleanly when the shared gate says the day's routine share is used up, and continues
  on the next run.
"""

import datetime as dt
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import SyncRun, SyncState
from app.sync.common import day, id_map, ts, upsert
from app.sync.reference import Ctx
from app.sync.specs import LINK_TARGETS, SPECS, Spec
from app.zoho_books import ZohoBooksClient, ZohoBooksError


def records_at(body: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """The records in a Zoho answer; `key` may be a dotted path such as data.payment_terms."""
    cur: Any = body
    for part in key.split("."):
        cur = cur.get(part) if isinstance(cur, dict) else None
    return cur if isinstance(cur, list) else []


def _state(session: Session, module: str) -> SyncState:
    st = session.get(SyncState, module, with_for_update=True)
    if st is None:
        st = SyncState(module=module, import_status="pending", import_cursor={}, records_total=0)
        session.add(st)
        session.flush()
    return st


def _links(session: Session, org: str) -> dict[str, dict[str, int]]:
    out = {}
    for name in LINK_TARGETS:
        out[name] = id_map(session, SPECS[name].model, org)
    return out


RESERVED = "Zoho budget: the rest of today's Purchases calls are kept for the nightly catch-up"


def save_page(
    session: Session,
    client: ZohoBooksClient,
    spec: Spec,
    records: list[dict[str, Any]],
    org: str,
    now: dt.datetime,
    priority: str,
    counts: dict[str, int],
    errors: list[dict[str, Any]],
    page: int,
    st: SyncState,
    call_cap: int | None = None,
) -> list[str]:
    """Save one listed page. A record already stored at the same or a newer version gets no detail call.
    Returns the Zoho ids on the page (for the weekly deletion check). The caller commits."""
    ctx = Ctx(session=session, org=org, now=now, links=_links(session, org))
    ids: list[str] = []
    for rec in records:
        zid = spec.id_of(rec) if spec.id_of else str(rec.get(spec.id_field) or "")
        if not zid:
            errors.append({"page": page, "error": f"record without {spec.id_field}"})
            continue
        ids.append(zid)
        listed = ts(rec.get("last_modified_time"))
        if spec.detail_key and listed is not None:
            # Already stored at the same or a newer version: no detail call (saves Zoho calls on re-runs).
            stored = session.execute(
                select(spec.model.zoho_last_modified, spec.model.deleted_in_zoho).where(
                    spec.model.zoho_org_id == org, spec.model.zoho_id == zid
                )
            ).first()
            if stored is not None and stored[0] is not None and stored[0] >= listed:
                if stored[1]:  # listed again in Zoho: not deleted after all
                    session.execute(
                        update(spec.model)
                        .where(spec.model.zoho_org_id == org, spec.model.zoho_id == zid)
                        .values(deleted_in_zoho=False)
                    )
                counts["unchanged"] += 1
                continue
        full = rec
        if spec.detail_key:
            if call_cap is not None and client.calls >= call_cap:
                raise ZohoBooksError(RESERVED)
            detail = client.get(f"{spec.path}/{zid}", None, priority).get(spec.detail_key, {})
            full = {**rec, **detail}
        modified = ts(full.get("last_modified_time"))
        state, row = upsert(session, spec.model, org, zid, modified, spec.fields(full, ctx), full, now)
        counts[state] += 1
        if spec.children and state != "unchanged":
            spec.children(ctx, row, full)
        if modified and (st.last_modified_seen is None or modified > st.last_modified_seen):
            st.last_modified_seen = modified
    return ids


def import_module(
    session: Session,
    client: ZohoBooksClient,
    module: str,
    org: str,
    actor: str,
    restart: bool = False,
    max_pages: int | None = None,
    priority: str = "routine",
    since: dt.date | None = None,
    call_cap_fn: Callable[[ZohoBooksClient], int | None] | None = None,
) -> dict[str, Any]:
    """call_cap_fn: before each page, the client call count at which to stop (keeps a reserve), or None."""
    spec: Spec = SPECS[module]
    now = dt.datetime.now(dt.UTC)
    st = _state(session, module)
    if restart or st.import_status == "done":
        st.import_cursor = {}
    st.import_status, st.last_error = "running", None
    run = SyncRun(kind="import", module=module, status="running")
    session.add(run)
    session.commit()

    start_page = int((st.import_cursor or {}).get("page", 1))
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    errors: list[dict[str, Any]] = []
    pages_done = 0
    calls_before = client.calls
    finished = False
    since_reached = False
    try:
        params = {**spec.params}
        if spec.paged:
            params["page"] = start_page
            pages = client.pages(spec.path, spec.list_key, params, priority)
        else:
            pages = iter([(1, records_at(client.get(spec.path, params, priority), spec.list_key))])
        for page, records in pages:
            st = _state(session, module)
            cap = call_cap_fn(client) if call_cap_fn else None
            if cap is not None and client.calls >= cap:
                raise ZohoBooksError(RESERVED)
            save_page(session, client, spec, records, org, now, priority, counts, errors, page, st, cap)
            st.import_cursor = {"page": page + 1}
            session.commit()  # this page's records and its checkpoint, together
            pages_done += 1
            if max_pages and pages_done >= max_pages:
                break
            dates = [d for d in (day(r.get("date")) for r in records) if d]
            if since and dates and max(dates) < since:  # newest first: everything after this page is older
                since_reached = True
                break
        else:
            finished = True
    except ZohoBooksError as exc:
        session.rollback()
        budget = str(exc).startswith("Zoho budget")
        errors.append({"error": str(exc)[:300], "budget": budget})

    st = _state(session, module)
    st.records_total = session.query(spec.model).filter(spec.model.zoho_org_id == org).count()
    if finished:
        st.import_status, st.import_cursor = "done", {}
    else:
        # A used-up daily budget is a pause (continue tomorrow), not a failure.
        st.import_status = "failed" if errors and not errors[-1].get("budget") else "paused"
        st.last_error = errors[-1]["error"] if errors else None
    run = session.get(SyncRun, run.id)
    run.status = st.import_status
    run.finished_at = dt.datetime.now(dt.UTC)
    run.calls_used = client.calls - calls_before
    run.created, run.updated, run.unchanged = counts["created"], counts["updated"], counts["unchanged"]
    run.errors = errors[:50]
    audit.record(
        session,
        actor=actor,
        action="purchases.import",
        subject_type="module",
        subject_id=module,
        detail={**counts, "status": st.import_status, "calls": run.calls_used, "pages": pages_done},
    )
    session.commit()
    out = {"module": module, "status": st.import_status, "pages": pages_done, "calls": run.calls_used, **counts,
           "records_total": st.records_total, "errors": errors[:5]}  # fmt: skip
    if since_reached:
        out["note"] = f"stopped at documents older than {since}: run again without --since for older history"
    return out
