"""Turn queued webhook events into fresh reads from Zoho (design v4, 7.3-7.4).

- Settle window: an event waits `settle` seconds so several changes to the same record become ONE read.
- One read per record: all due events of the same (module, record) are handled together.
- Payments made and vendor credits change bills without editing them: their allocations queue a re-read of every
  bill they touch (merged with any other pending event for that bill).
- Errors: retried with back-off (1 min, 5 min, 30 min, 2 h, 6 h), then `failed` (shown on Sync status; the nightly
  run catches the record anyway). A used-up budget is not an error: the event waits an hour.
- Rows are taken with FOR UPDATE SKIP LOCKED, so two workers can never handle the same event.
"""

import datetime as dt
import hashlib
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Event
from app.sync.single import refresh_record
from app.zoho_books import ZohoBooksClient, ZohoBooksError

BACKOFF = (60, 300, 1800, 7200, 21600)
MAX_ATTEMPTS = len(BACKOFF) + 1


def enqueue(
    session: Session, module: str, zoho_id: str, modified: str, payload: dict[str, Any] | None = None
) -> bool:
    """Queue one event; False when the same (module, record, modified) is already queued (a duplicate)."""
    res = session.execute(
        insert(Event)
        .values(module=module, zoho_id=zoho_id, zoho_modified=modified or "", payload=payload or {})
        .on_conflict_do_nothing(constraint="uq_pur_events_key")
        .returning(Event.id)
    )
    return res.scalar() is not None


def bills_touched(module: str, rec: dict[str, Any]) -> list[str]:
    if module == "vendor_payments":
        rows = rec.get("bills") or []
    elif module == "vendor_credits":
        rows = rec.get("bills_credited") or rec.get("bills") or []
    else:
        return []
    return sorted({str(b.get("bill_id")) for b in rows if b.get("bill_id")})


def process_due(
    session: Session,
    client: ZohoBooksClient,
    org: str,
    now: dt.datetime | None = None,
    settle: int = 60,
    limit: int = 100,
) -> dict[str, int]:
    now = now or dt.datetime.now(dt.UTC)
    rows = list(
        session.scalars(
            select(Event)
            .where(
                Event.status == "received",
                Event.next_attempt_at <= now,
                Event.received_at <= now - dt.timedelta(seconds=settle),
            )
            .order_by(Event.received_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    groups: dict[tuple[str, str], list[Event]] = defaultdict(list)
    for e in rows:
        groups[(e.module, e.zoho_id)].append(e)
    out = {"events": len(rows), "records": len(groups), "done": 0, "retry": 0, "failed": 0, "bills_queued": 0}
    for (module, zid), events in groups.items():
        try:
            state, rec = refresh_record(session, client, module, zid, org, "essential")
            for b in bills_touched(module, rec):
                # Key fits the 40-character column: one re-read per bill per version of this payment or credit.
                key = hashlib.sha1(
                    f"{module}:{zid}:{rec.get('last_modified_time', '')}".encode()
                ).hexdigest()[:32]
                if enqueue(session, "bills", b, f"via:{key}"):
                    out["bills_queued"] += 1
            for e in events:
                e.status, e.processed_at, e.error = "done", now, None
                e.payload = {**(e.payload or {}), "result": state}
            out["done"] += len(events)
        except ZohoBooksError as exc:
            msg = str(exc)[:500]
            for e in events:
                e.error = msg
                if msg.startswith("Zoho budget") or msg.startswith("Zoho gate unavailable"):
                    e.next_attempt_at = now + dt.timedelta(
                        hours=1
                    )  # not the event's fault: no attempt counted
                    out["retry"] += 1
                    continue
                e.attempts += 1
                if e.attempts >= MAX_ATTEMPTS:
                    e.status = "failed"
                    out["failed"] += 1
                else:
                    e.next_attempt_at = now + dt.timedelta(seconds=BACKOFF[e.attempts - 1])
                    out["retry"] += 1
        session.commit()
    session.commit()
    return out
