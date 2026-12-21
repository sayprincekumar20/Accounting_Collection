"""Customer contacts for the collections: CRM contacts, the Inventory link of each customer and the one contact to use.

Read-only towards Zoho (needs the backend's own Zoho keys). Same selection rule as the n8n fetch, see domain/contact_pick.
"""

import time
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import zoho as zoho_api
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.client_rows import to_dashboard_row
from app.domain.clients_build import build_branch, group_clients
from app.domain.contact_pick import directory_entry
from app.domain.data_quality import (
    contact_findings,
    duplicate_accounts,
    similar_names,
    spelling_variants,
    split_parents,
)
from app.domain.invoice_rules import is_collectible
from app.domain.payer import Account
from app.domain.payer_row import billed_to_parent
from app.domain.sales_team import apply_sales_team
from app.models import Approval, AuditLog, CrmAccount, CrmContact, InventoryCustomer, Invoice, SalesTeamMember
from app.security import acting_user, require_service
from app.switch_gate import require_core_or_dry_run
from app.zoho_client import ZohoError, direct_enabled

router = APIRouter(prefix="/v1", tags=["contacts"], dependencies=[Depends(require_service)])
SWITCH = "wave2.zoho_sync"
STALE_AFTER = timedelta(days=7)


class ContactSyncRequest(BaseModel):
    dry_run: bool = False
    max_customer_calls: int = 400  # Inventory customers are read one by one; the rest is done on the next run


def _contact_row(rec: dict[str, Any]) -> CrmContact:
    acct = rec.get("Account_Name")
    of = rec.get("Contact_of")
    return CrmContact(
        id=str(rec["id"]),
        account_id=str(acct["id"]) if isinstance(acct, dict) and acct.get("id") else None,
        full_name=rec.get("Full_Name"),
        mobile=rec.get("Mobile"),
        phone=rec.get("Phone"),
        email=rec.get("Email"),
        contact_of=of if isinstance(of, list) else ([of] if of else []),
        is_primary=str(rec.get("Account_Primary_Contact")).strip().lower() in ("true", "yes"),
        modified_time=rec.get("Modified_Time"),
    )


def _collectible_customers(session: Session, settings: Settings) -> dict[str, str]:
    out: dict[str, str] = {}
    for i in session.scalars(select(Invoice).where(Invoice.deleted.is_(False))):
        if i.customer_id and is_collectible(i.balance, i.total, i.status, False, settings.min_balance_pct):
            out[i.customer_id] = i.customer_name or ""
    return out


@router.post("/contacts/sync")
def sync_contacts(
    body: ContactSyncRequest, session: Session = Depends(get_session), user: str = Depends(acting_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:  # fmt: skip
    """Loads every CRM contact, then the Inventory record (CRM links, payment terms) of each customer that has a
    collectible invoice and is new or older than 7 days. Never writes to Zoho."""
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    if not direct_enabled(settings):
        raise HTTPException(status_code=503, detail="The Zoho keys (ZOHO_CLIENT_ID, ...) are not configured")
    zoho = zoho_api.zoho_factory(settings)
    try:
        contacts = zoho.contacts()
    except (httpx.HTTPError, ZohoError, KeyError) as exc:
        raise HTTPException(status_code=502, detail=f"Zoho could not be read: {str(exc)[:150]}") from exc
    existing = session.scalar(select(func.count()).select_from(CrmContact)) or 0
    if existing and len(contacts) < existing * 0.5:
        raise HTTPException(status_code=409, detail=f"Zoho returned {len(contacts)} contacts but {existing} are stored: refusing to drop more than half")  # fmt: skip
    customers = _collectible_customers(session, settings)
    known = {c.customer_id: c.fetched_at for c in session.scalars(select(InventoryCustomer))}
    cutoff = datetime.now(UTC) - STALE_AFTER
    todo = [c for c in customers if c not in known or known[c] < cutoff]
    batch = todo[: max(0, body.max_customer_calls)]
    summary = {"crm_contacts": len(contacts), "customers_with_open_invoices": len(customers),
               "customers_to_read": len(todo), "customers_read_now": len(batch)}  # fmt: skip
    if body.dry_run:
        return {"dry_run": True, **summary}
    for rec in contacts:
        session.merge(_contact_row(rec))
    session.execute(delete(CrmContact).where(CrmContact.id.not_in([str(r["id"]) for r in contacts])))
    failed = 0
    for n, cid in enumerate(batch):
        if n and settings.zoho_call_gap_seconds:
            time.sleep(settings.zoho_call_gap_seconds)
        try:
            c = zoho.inventory_customer(cid)
        except (httpx.HTTPError, ZohoError) as exc:
            failed += 1
            if failed > 20:
                raise HTTPException(status_code=502, detail=f"Too many Inventory read errors, stopped: {str(exc)[:100]}") from exc  # fmt: skip
            continue
        terms = c.get("payment_terms")
        session.merge(InventoryCustomer(
            customer_id=cid, contact_name=c.get("contact_name"), zcrm_contact_id=c.get("zcrm_contact_id") or None,
            zcrm_account_id=c.get("zcrm_account_id") or None,
            payment_terms=int(terms) if str(terms or "").lstrip("-").isdigit() else None,
            payment_terms_label=c.get("payment_terms_label"), email=c.get("email"), phone=c.get("phone"),
            mobile=c.get("mobile"), fetched_at=datetime.now(UTC),
        ))  # fmt: skip
    summary["failed_reads"] = failed
    session.add(AuditLog(actor=user, action="contacts.sync", subject_type="crm_contacts", detail=summary))
    try:
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(
            status_code=500, detail=f"Saving failed: {type(exc).__name__}: {str(exc)[:300]}"
        ) from exc
    return summary


def _dict(row: Any, cols: tuple[str, ...]) -> dict[str, Any]:
    return {c: getattr(row, c) for c in cols}


@router.get("/customers/directory")
def directory(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """For every customer with a collectible invoice: the contact to use, its terms, parent and owner. Read-only."""
    return build_directory(session, settings)


def build_directory(session: Session, settings: Settings) -> dict[str, Any]:
    customers = _collectible_customers(session, settings)
    inv = {c.customer_id: c for c in session.scalars(select(InventoryCustomer))}
    contacts = list(session.scalars(select(CrmContact)))
    by_account: dict[str, list[dict[str, Any]]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    cols = (
        "id",
        "account_id",
        "full_name",
        "mobile",
        "phone",
        "email",
        "contact_of",
        "is_primary",
        "modified_time",
    )
    for c in contacts:
        d = _dict(c, cols)
        by_id[c.id] = d
        if c.account_id:
            by_account.setdefault(c.account_id, []).append(d)
    accounts = {a.zoho_id: a for a in session.scalars(select(CrmAccount))}
    acols = (
        "zoho_id",
        "name",
        "parent_account",
        "parent_account_id",
        "bill_to_parent",
        "credit_terms",
        "credit_limit",
        "industry",
        "owner_name",
        "collection_schedule",
    )
    payer_accounts = {
        a.zoho_id: Account(
            a.zoho_id, a.name, a.account_level, a.parent_account_id, a.bill_to_parent, a.owner_name,
            tuple(str(x) for x in (a.collection_schedule or [])),
        )
        for a in accounts.values()
    }  # fmt: skip
    rows = []
    for cid, name in customers.items():
        i = inv.get(cid)
        idict = _dict(i, ("payment_terms", "payment_terms_label", "email", "phone", "mobile")) if i else {}
        linked = by_id.get(i.zcrm_contact_id or "") if i else None
        acct_id = (i.zcrm_account_id if i else None) or (linked or {}).get("account_id") or ""
        acct = accounts.get(acct_id)
        parent_id = (acct.parent_account_id if acct else None) or ""
        entry = directory_entry(cid, name, idict, by_account.get(acct_id, []), linked,
                                _dict(acct, acols) if acct else None, by_account.get(parent_id, []))  # fmt: skip
        # "Bill to parent" ticked: the branch joins its paying parent's row and uses the parent's own contact.
        rows.append(entry | (billed_to_parent(acct_id, payer_accounts, by_account) or {}))
    rows.sort(key=lambda r: r["customer_name"].lower())
    return {
        "customers": len(rows),
        "with_email": sum(1 for r in rows if r["email"]),
        "with_phone": sum(1 for r in rows if r["phone"]),
        "without_contact_details": sum(1 for r in rows if not r["email"] and not r["phone"]),
        "not_linked_to_crm": sum(1 for r in rows if not r["crm_linked"]),
        "inventory_not_read_yet": sum(1 for r in rows if r["customer_id"] not in inv),
        "rows": rows,
    }


def build_clients(session: Session, settings: Settings, today: str) -> list[dict[str, Any]]:
    """The collection clients as the backend would build them from Zoho (nothing is stored)."""
    entries = {r["customer_id"]: r for r in build_directory(session, settings)["rows"]}
    by_customer: dict[str, list[dict[str, Any]]] = {}
    cols = ("invoice_number", "balance", "total", "due_date", "invoice_date", "salesperson_name", "raw")
    for i in session.scalars(select(Invoice).where(Invoice.deleted.is_(False))):
        if i.customer_id in entries and is_collectible(
            i.balance, i.total, i.status, False, settings.min_balance_pct
        ):
            by_customer.setdefault(i.customer_id, []).append(_dict(i, cols))
    branches = []
    for cid, invs in by_customer.items():
        b = build_branch(entries[cid], sorted(invs, key=lambda x: x["due_date"] or ""), today)
        if b:
            branches.append(b)
    clients = group_clients(branches)
    apply_sales_team(
        clients,
        {m.name_key for m in session.scalars(select(SalesTeamMember))},
        settings.employee_owners,
    )
    return clients


@router.get("/clients/built")
def clients_built(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    today: str | None = None,
) -> dict[str, Any]:
    """Preview of the clients the backend builds from Zoho (read-only; the dashboard does not use it yet)."""
    day = today or datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
    rows = build_clients(session, settings, day)
    return {
        "as_of": day, "clients": len(rows),
        "with_contact": sum(1 for r in rows if r["preferred_channel"] != "NONE"),
        "no_contact": sum(1 for r in rows if r["preferred_channel"] == "NONE"),
        "internal": sum(1 for r in rows if r["internal_account"]),
        "total": round(sum(r["collection_amount"] for r in rows), 2), "rows": rows,
    }  # fmt: skip


@router.get("/clients/rows")
def clients_rows(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """The clients built from Zoho, in the row shape the dashboard reads (the approval's unticked invoices marked).
    Read-only; nothing comes from n8n."""
    now = datetime.now(ZoneInfo("Asia/Manila"))
    clients = build_clients(session, settings, now.date().isoformat())
    excluded: dict[str, set[str]] = {}
    for a in session.scalars(select(Approval)):
        excluded[a.company_key] = {str(x) for x in (a.excluded_invoices or [])}
    rows = [to_dashboard_row(c, excluded, datetime.now(UTC).isoformat()) for c in clients]
    return {"as_of": now.date().isoformat(), "count": len(rows), "rows": rows}


@router.get("/data-quality")
def data_quality(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    today: str | None = None,
) -> dict[str, Any]:
    """What to clean in Zoho: duplicate accounts, spelling variants, split parents, bad numbers and emails. Read-only."""
    day = today or datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
    clients = build_clients(session, settings, day)
    accounts = [
        _dict(a, ("zoho_id", "name", "customer_status", "parent_account"))
        for a in session.scalars(select(CrmAccount))
    ]
    parents = [c["client_name"] for c in clients]
    findings = contact_findings(clients)
    out = {
        "duplicate_crm_accounts": duplicate_accounts(accounts),
        "parent_spelling_variants": spelling_variants(parents + [a["parent_account"] for a in accounts if a["parent_account"]]),
        "similar_parent_names": similar_names(sorted(set(parents))),
        "parents_split_over_several_contacts": split_parents(clients),
        "no_contact": [c["client"] if "client" in c else c["client_name"] for c in clients if c["preferred_channel"] == "NONE"],
        **findings,
    }  # fmt: skip
    out["counts"] = {k: len(v) for k, v in out.items()}
    return out
