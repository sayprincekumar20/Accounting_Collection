"""Webhooks from Zoho (Inventory invoices, CRM accounts), relayed by the dashboard. Receives and stores only:
nothing here calls Zoho, sends a message or places a call.

Switch wave2.zoho_sync: n8n = refused (409), shadow = every event is logged but nothing is applied,
core = logged and applied (invoice copy / CRM account fields updated)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.domain.accounts import name_key
from app.domain.zoho_events import invoice_fields, parse_event
from app.models import CrmAccount, FeatureSwitch, Invoice, ZohoEvent
from app.security import require_service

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
            parent = r.get("Parent_Account")
            session.merge(CrmAccount(
                zoho_id=ev["record_id"], name=name, name_key=name_key(name), customer_status=r.get("Customer_Status"),
                channel=r.get("Channel"), sub_channel=r.get("Sub_Channel"), account_level=r.get("Account_Level"),
                parent_account=parent.get("name") if isinstance(parent, dict) else parent,
                collection_schedule=r.get("Collection_Schedule") or [], modified_time=r.get("Modified_Time"),
            ))  # fmt: skip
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
def status(session: Session = Depends(get_session)) -> dict[str, Any]:
    last = session.scalar(select(func.max(ZohoEvent.received_at)))
    by_kind = dict(session.execute(select(ZohoEvent.kind, func.count()).group_by(ZohoEvent.kind)).all())
    live = session.scalar(select(func.count()).select_from(Invoice).where(Invoice.deleted.is_(False))) or 0
    open_balance = session.scalar(
        select(func.coalesce(func.sum(Invoice.balance), 0)).where(
            Invoice.deleted.is_(False), Invoice.balance > 0, Invoice.status != "void"
        )
    )
    return {"last_event_at": last.isoformat() if last else None, "events_by_kind": by_kind,
            "invoices": live, "open_balance": float(open_balance or 0)}  # fmt: skip
