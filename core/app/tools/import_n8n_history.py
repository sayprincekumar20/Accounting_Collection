"""Copies past conversations, promises and escalations from the landed n8n rows into the context tables.

READ-ONLY toward n8n: it reads `n8n_rows` (land them first with
    python -m app.tools.import_n8n --tables conversations,promise_history,escalations,issue_log,weekly_remarks,approval_batches).
Safe to run again: messages are matched by channel + external id, promises by client + time, escalations by ref.
    python -m app.tools.import_n8n_history --dry-run     # counts only
    python -m app.tools.import_n8n_history
"""

import argparse
import json
import sys
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.approvals import company_key
from app.domain.cycle import cycle_start
from app.models import ApprovalBatch, ClientMessage, Escalation, IssueEvent, N8nRow, Promise, WeeklyRemark

HANDLED = {"handled", "resolved", "done", "closed"}


def _when(value: Any) -> datetime:
    text = str(value or "").strip().replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(UTC)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _rows(session: Session, table: str) -> list[dict[str, Any]]:
    return [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == table))]


def _counts() -> dict[str, int]:
    return {"read": 0, "inserted": 0, "duplicates": 0, "skipped": 0}


def run_import(
    session: Session, *, known_clients: dict[str, str], owing: set[str] | None = None, dry_run: bool = False
) -> dict[str, dict[str, int]]:
    """known_clients: client_id -> name of the clients the backend knows. owing: clients with an open balance
    (a promise whose date has passed is 'broken' for them, 'kept' for the others; None leaves it 'open')."""
    out = {
        "messages": _counts(),
        "promises": _counts(),
        "escalations": _counts(),
        "issue_events": _counts(),
        "weekly_remarks": _counts(),
        "approval_batches": _counts(),
    }
    seen_msg = set(
        session.scalars(select(ClientMessage.external_id).where(ClientMessage.external_id.is_not(None)))
    )
    for r in _rows(session, "conversations"):
        c = out["messages"]
        c["read"] += 1
        cid = str(r.get("client_id") or "")
        ext = f"n8n-conversations-{r.get('turn_id')}"
        if cid not in known_clients:
            c["skipped"] += 1
        elif ext in seen_msg:
            c["duplicates"] += 1
        else:
            when = _when(r.get("timestamp"))
            c["inserted"] += 1
            seen_msg.add(ext)
            if not dry_run:
                direction = "in" if str(r.get("direction", "")).lower().startswith("in") else "out"
                session.add(ClientMessage(
                    client_id=cid, company_key=company_key(cid), channel=str(r.get("channel") or "")[:30],
                    direction=direction, subject="", body=str(r.get("message_text") or "")[:8000],
                    external_id=ext, occurred_at=when, cycle_start=cycle_start(when), invoice_numbers=[],
                    thread_id=str(r.get("thread_id") or "")[:200],
                    source="reminder" if "REMINDER" in str(r.get("turn_id") or "").upper() else "n8n_import",
                ))  # fmt: skip
    seen_prom = {(p.client_id, p.created_at) for p in session.scalars(select(Promise))}
    today = datetime.now(UTC).date()
    for r in _rows(session, "promise_history"):
        c = out["promises"]
        c["read"] += 1
        cid, when, day = str(r.get("client_id") or ""), _when(r.get("timestamp")), _day(r.get("promise_date"))
        if cid not in known_clients or day is None:
            c["skipped"] += 1
        elif (cid, when) in seen_prom:
            c["duplicates"] += 1
        else:
            c["inserted"] += 1
            seen_prom.add((cid, when))
            if not dry_run:
                status = "open"
                if day < today and owing is not None:
                    status = "broken" if cid in owing else "kept"
                session.add(Promise(
                    client_id=cid, company_key=company_key(cid), promise_date=day,
                    reason=str(r.get("reason") or "")[:60], channel=str(r.get("channel") or "")[:30],
                    status=status, created_at=when,
                ))  # fmt: skip
    seen_ref = set(session.scalars(select(Escalation.ref)))
    for r in _rows(session, "escalations"):
        c = out["escalations"]
        c["read"] += 1
        cid, ref = str(r.get("client_id") or ""), str(r.get("ref") or "")
        if cid not in known_clients or not ref:
            c["skipped"] += 1
        elif ref in seen_ref:
            c["duplicates"] += 1
        else:
            c["inserted"] += 1
            seen_ref.add(ref)
            if not dry_run:
                done = str(r.get("status") or "").lower() in HANDLED
                session.add(Escalation(
                    ref=ref[:120], client_id=cid, company_key=company_key(cid),
                    client_name=str(r.get("client_name") or known_clients[cid])[:200],
                    channel=str(r.get("channel") or "")[:30], reason=str(r.get("reason") or "")[:300],
                    summary=str(r.get("message") or "")[:8000], status="resolved" if done else "open",
                    assigned_to=str(r.get("handled_by") or "")[:120], created_at=_when(r.get("timestamp")),
                    resolved_at=_when(r.get("handled_at")) if done and r.get("handled_at") else None,
                ))  # fmt: skip
    seen_ev = {(e.issue_id, e.event, e.at) for e in session.scalars(select(IssueEvent))}
    for r in _rows(session, "issue_log"):
        c = out["issue_events"]
        c["read"] += 1
        issue_id, event, at = (
            str(r.get("issue_id") or ""),
            str(r.get("event") or "").upper(),
            _when(r.get("timestamp")),
        )
        if not issue_id or not event:
            c["skipped"] += 1
        elif (issue_id, event, at) in seen_ev:
            c["duplicates"] += 1
        else:
            c["inserted"] += 1
            seen_ev.add((issue_id, event, at))
            if not dry_run:
                session.add(IssueEvent(
                    issue_id=issue_id[:200], issue_kind=str(r.get("issue_kind") or "").upper()[:12],
                    ref=str(r.get("ref") or "")[:80], event=event[:12], summary=str(r.get("summary") or "")[:1000],
                    detail=str(r.get("detail") or "")[:8000], actor=str(r.get("actor") or "")[:80], at=at,
                ))  # fmt: skip
    seen_wr = {(w.client_id, w.invoice_number, w.week) for w in session.scalars(select(WeeklyRemark))}
    for r in _rows(session, "weekly_remarks"):
        c = out["weekly_remarks"]
        c["read"] += 1
        cid, no, week = (
            str(r.get("client_id") or ""),
            str(r.get("invoice_number") or ""),
            _day(r.get("as_of")),
        )
        if not cid or not no or week is None:
            c["skipped"] += 1
        elif (cid, no, week) in seen_wr:
            c["duplicates"] += 1
        else:
            c["inserted"] += 1
            seen_wr.add((cid, no, week))
            if not dry_run:
                session.add(WeeklyRemark(client_id=cid[:250], invoice_number=no[:60], week=week,
                                         remarks=str(r.get("remarks") or "")[:500]))  # fmt: skip
    seen_b = set(session.scalars(select(ApprovalBatch.batch_id)))
    for r in _rows(session, "approval_batches"):
        c = out["approval_batches"]
        c["read"] += 1
        bid = str(r.get("batch_id") or "")
        try:
            clients = json.loads(str(r.get("clients_json") or "[]"))
        except ValueError:
            clients = None
        when = str(r.get("approved_at") or "")
        if not bid or not isinstance(clients, list) or not when[:4].isdigit():
            c["skipped"] += 1
        elif bid in seen_b:
            c["duplicates"] += 1
        else:
            c["inserted"] += 1
            seen_b.add(bid)
            if not dry_run:
                session.add(ApprovalBatch(
                    batch_id=bid[:160], approved_at=_when(when), approved_by=str(r.get("approved_by") or "")[:80],
                    source=str(r.get("source") or "n8n")[:40], client_count=len(clients),
                    balance_at_approval=float(r.get("balance_at_approval") or 0),
                    overdue_at_approval=float(r.get("overdue_at_approval") or 0),
                    clients=clients, note=str(r.get("note") or "")[:500],
                ))  # fmt: skip
    if not dry_run:
        session.commit()
    return out


def main() -> None:
    from app.api.contacts import build_clients
    from app.config import get_settings
    from app.db import get_engine

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    day = datetime.now(UTC).date().isoformat()
    with Session(get_engine()) as session:
        clients = build_clients(session, get_settings(), day)
        known = {c["client_id"]: c.get("client_name", "") for c in clients}
        owing = {c["client_id"] for c in clients if float(c.get("collection_amount") or 0) > 0}
        print(
            json.dumps(run_import(session, known_clients=known, owing=owing, dry_run=args.dry_run), indent=2)
        )


if __name__ == "__main__":
    sys.exit(main())
