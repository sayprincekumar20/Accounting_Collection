"""Webhooks from Zoho (Inventory invoices, CRM accounts), relayed by the dashboard. Receives and stores only:
nothing here calls Zoho, sends a message or places a call.

Switch wave2.zoho_sync: n8n = refused (409), shadow = every event is logged but nothing is applied,
core = logged and applied (invoice copy / CRM account fields updated)."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.domain.accounts import name_key
from app.domain.invoice_rules import counter_date, is_collectible, rule_due_date
from app.domain.zoho_events import invoice_fields, parse_event
from app.models import AuditLog, CrmAccount, FeatureSwitch, Invoice, ZohoEvent
from app.security import acting_user, require_service
from app.switch_gate import require_core_or_dry_run
from app.zoho_client import ZohoClient, ZohoError, direct_enabled

router = APIRouter(prefix="/v1", tags=["zoho"], dependencies=[Depends(require_service)])
SWITCH = "wave2.zoho_sync"


@router.post("/zoho/events")
def receive_event(body: dict[str, Any], session: Session = Depends(get_session)) -> dict[str, Any]:
    row = session.get(FeatureSwitch, SWITCH)
    mode = row.mode if row else "missing"
    if mode not in ("shadow", "core"):
        raise HTTPException(
            status_code=409, detail=f"{SWITCH} is on '{mode}': Zoho events are not accepted yet"
        )
    ev = parse_event(body)
    applied, note = False, None
    if ev["kind"] == "unknown":
        note = "not recognised"
    elif mode == "shadow":
        note = "shadow: logged only"
    elif ev["kind"] == "invoice" and ev["record_id"]:
        inv = session.get(Invoice, ev["record_id"]) or Invoice(invoice_id=ev["record_id"], raw={})
        if ev["action"] == "delete":
            inv.deleted = True
        else:
            for k, v in invoice_fields(ev["record"]).items():
                setattr(inv, k, v)
            inv.deleted = False
            inv.raw = ev["record"]
        session.add(inv)
        applied = True
    elif ev["kind"] == "account" and ev["record_id"]:
        r = ev["record"]
        name = str(r.get("Account_Name") or "")
        if name and ev["action"] != "delete":
            # Only the fields the event carries (and Zoho filled in) change: a rule that does not send the parent,
            # Bill to parent or schedule must not blank what the refresh stored.
            acc = session.get(CrmAccount, ev["record_id"]) or CrmAccount(zoho_id=ev["record_id"], name=name,
                                                                         name_key=name_key(name))  # fmt: skip
            acc.name, acc.name_key = name, name_key(name)
            for src, attr in (("Customer_Status", "customer_status"), ("Channel", "channel"),
                              ("Sub_Channel", "sub_channel"), ("Account_Level", "account_level"),
                              ("Modified_Time", "modified_time")):  # fmt: skip
                if r.get(src) not in (None, ""):
                    setattr(acc, attr, r.get(src))
            if isinstance(r.get("Bill_to_parent"), bool):
                acc.bill_to_parent = r.get("Bill_to_parent")
            parent = r.get("Parent_Account")
            if isinstance(parent, dict) and parent.get("name"):
                acc.parent_account = parent.get("name")
            elif isinstance(parent, str) and parent:
                acc.parent_account = parent
            if r.get("Collection_Schedule"):
                acc.collection_schedule = r.get("Collection_Schedule")
            session.add(acc)
            applied = True
        elif ev["action"] == "delete":
            gone = session.get(CrmAccount, ev["record_id"])
            if gone:
                session.delete(gone)
            applied = True
        else:
            note = "no Account_Name in the event"
    elif ev["kind"] in ("payment", "creditnote"):
        note = "recorded: the invoice it touches is refreshed by the safety poll"
    session.add(ZohoEvent(source=ev["source"], kind=ev["kind"], action=ev["action"], record_id=ev["record_id"],
                          applied=applied, note=note, payload=body))  # fmt: skip
    session.commit()
    return {"ok": True, "kind": ev["kind"], "action": ev["action"], "applied": applied, "mode": mode}


@router.get("/zoho/status")
def status(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    last = session.scalar(select(func.max(ZohoEvent.received_at)))
    by_kind = dict(session.execute(select(ZohoEvent.kind, func.count()).group_by(ZohoEvent.kind)).all())
    stored = list(session.scalars(select(Invoice).where(Invoice.deleted.is_(False))))
    keep = [
        i for i in stored if is_collectible(i.balance, i.total, i.status, False, settings.min_balance_pct)
    ]
    open_ = [i for i in stored if float(i.balance or 0) > 0 and i.status not in ("void", "closed")]
    ignored = [i for i in open_ if i not in keep]
    return {
        "last_event_at": last.isoformat() if last else None, "events_by_kind": by_kind,
        "invoices_stored": len(stored), "min_balance_pct": settings.min_balance_pct,
        "collectible": len(keep), "collectible_total": round(sum(float(i.balance or 0) for i in keep), 2),
        "ignored_small_balance": len(ignored), "ignored_total": round(sum(float(i.balance or 0) for i in ignored), 2),
    }  # fmt: skip


@router.get("/invoices/summary")
def invoice_summary(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
    today: str | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Open balance per customer from the live copy, after the business rule (small leftovers ignored).
    Overdue = due date (counter date + payment terms, see invoice_rules) before `today` (default: today in Manila).
    Read-only."""
    day = today or datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
    stored = session.scalars(select(Invoice).where(Invoice.deleted.is_(False)))
    by_customer: dict[str, dict[str, Any]] = {}
    for i in stored:
        if not is_collectible(i.balance, i.total, i.status, False, settings.min_balance_pct):
            continue
        row = by_customer.setdefault(
            str(i.customer_id or i.customer_name),
            {"customer_id": i.customer_id, "customer_name": i.customer_name, "open_count": 0,
             "open_balance": 0.0, "overdue_count": 0, "overdue_balance": 0.0, "oldest_due": None},
        )  # fmt: skip
        bal = float(i.balance or 0)
        row["open_count"] += 1
        row["open_balance"] += bal
        due = rule_due_date(i.invoice_date, i.due_date, counter_date(i.raw))
        if due and due < day:
            row["overdue_count"] += 1
            row["overdue_balance"] += bal
            if row["oldest_due"] is None or due < row["oldest_due"]:
                row["oldest_due"] = due
    rows = sorted(by_customer.values(), key=lambda r: -r["overdue_balance"])
    for r in rows:
        r["open_balance"] = round(r["open_balance"], 2)
        r["overdue_balance"] = round(r["overdue_balance"], 2)
    return {
        "as_of": day, "customers": len(rows),
        "open_total": round(sum(r["open_balance"] for r in rows), 2),
        "overdue_total": round(sum(r["overdue_balance"] for r in rows), 2),
        "rows": rows,
    }  # fmt: skip


FEED_FILTERS = ("Status.Unpaid", "Status.OverDue", "Status.PartiallyPaid")
MAX_CALLS_PER_FILTER = 30


def get_feed_client() -> httpx.Client:
    return httpx.Client(timeout=150)


class InvoiceSyncRequest(BaseModel):
    dry_run: bool = False


def zoho_factory(settings: Settings) -> ZohoClient:
    return ZohoClient(settings)


def _read_feed(settings: Settings, http: httpx.Client, seen: dict[str, dict[str, Any]]) -> int:
    """The n8n read-only feed (workflow 37), used until the backend has its own Zoho client."""
    url = f"{settings.n8n_webhook_base.rstrip('/')}/invoices-feed"
    calls = 0
    try:
        for flt in FEED_FILTERS:
            page: int | None = 1
            for _ in range(MAX_CALLS_PER_FILTER):
                if page is None:
                    break
                res = http.post(url, headers={"x-feed-secret": settings.accounts_feed_secret},
                                json={"filter": flt, "page": page})  # fmt: skip
                res.raise_for_status()
                out = res.json()
                calls += 1
                for inv in out["invoices"]:
                    seen[str(inv["invoice_id"])] = inv
                page = out.get("next_page")
            else:
                raise HTTPException(
                    status_code=502, detail=f"{flt}: more pages than {MAX_CALLS_PER_FILTER} calls, stopped"
                )
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=502, detail=f"The invoices feed could not be read: {str(exc)[:150]}"
        ) from exc
    return calls


@router.post("/invoices/sync")
def sync_invoices(
    body: InvoiceSyncRequest, session: Session = Depends(get_session), user: str = Depends(acting_user),
    settings: Settings = Depends(get_settings), http: httpx.Client = Depends(get_feed_client),
) -> dict[str, Any]:  # fmt: skip
    """First load and safety poll: reads every open invoice through the read-only n8n feed (workflow 37), page by page.
    Open invoices that are no longer in the list (paid or voided since) are closed here. Never writes to Zoho."""
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    seen: dict[str, dict[str, Any]] = {}
    calls = 0
    if direct_enabled(settings):
        try:
            for _flt, inv in zoho_factory(settings).open_invoices():
                seen[str(inv["invoice_id"])] = inv
        except (httpx.HTTPError, ZohoError, KeyError) as exc:
            raise HTTPException(status_code=502, detail=f"Zoho could not be read: {str(exc)[:150]}") from exc
    else:
        if not settings.accounts_feed_secret:
            raise HTTPException(status_code=503, detail="ACCOUNTS_FEED_SECRET is not configured")
        calls = _read_feed(settings, http, seen)
    open_now = list(session.scalars(select(Invoice).where(Invoice.deleted.is_(False), Invoice.balance > 0)))
    gone = [i for i in open_now if i.invoice_id not in seen and i.status != "void"]
    if open_now and len(gone) > max(20, len(open_now) * 0.5):
        raise HTTPException(status_code=409, detail=f"{len(gone)} of {len(open_now)} stored open invoices are missing from the feed: refusing to close them")  # fmt: skip
    summary = {
        "feed_calls": calls,
        "open_in_zoho": len(seen),
        "stored_open_before": len(open_now),
        "would_close": len(gone),
    }
    if body.dry_run:
        return {"dry_run": True, **summary}
    for inv_id, rec in seen.items():
        inv = session.get(Invoice, inv_id) or Invoice(invoice_id=inv_id, raw={})
        for k, v in invoice_fields(rec).items():
            setattr(inv, k, v)
        inv.deleted = False
        inv.raw = rec
        session.add(inv)
    for inv in gone:
        inv.status, inv.balance = "closed", 0
    session.add(AuditLog(actor=user, action="invoices.sync", subject_type="invoices", detail=summary))
    session.commit()
    return {"synced": len(seen), "closed": len(gone), **summary}
