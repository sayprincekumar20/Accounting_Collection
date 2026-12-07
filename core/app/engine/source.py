"""Loads what the engine needs from the backend's own copy of Zoho (read-only) into the inputs of domain.engine_groups."""

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.engine_groups import InvoiceIn
from app.domain.invoice_rules import counter_date, is_collectible, rule_due_date
from app.domain.payer import Account
from app.models import CrmAccount, CrmContact, InventoryCustomer, Invoice

log = logging.getLogger("engine.source")
CONTACT_COLS = (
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


def _old_client_ids(session: Session, settings: Settings, today: str) -> dict[str, str]:
    """invoice number -> the client_id the old grouping gave it (history alias). Best effort: empty when it cannot be built."""
    from app.api.contacts import build_clients

    try:
        return {
            d["invoice_number"]: c["client_id"]
            for c in build_clients(session, settings, today)
            for b in c["branches"]
            for d in b["details"]
        }
    except Exception:  # an alias only: never stop a build for it
        log.exception("old client ids could not be built")
        return {}


def load_inputs(
    session: Session, settings: Settings, today: str
) -> tuple[list[InvoiceIn], dict[str, Account], dict[str, list[dict[str, Any]]]]:
    accounts_db = {a.zoho_id: a for a in session.scalars(select(CrmAccount))}
    accounts = {
        a.zoho_id: Account(
            a.zoho_id, a.name, a.account_level, a.parent_account_id, a.bill_to_parent, a.owner_name,
            tuple(str(x) for x in (a.collection_schedule or [])),
        )
        for a in accounts_db.values()
    }  # fmt: skip
    contacts_by_account: dict[str, list[dict[str, Any]]] = {}
    contact_account: dict[str, str] = {}
    for c in session.scalars(select(CrmContact)):
        if c.account_id:
            contacts_by_account.setdefault(c.account_id, []).append({k: getattr(c, k) for k in CONTACT_COLS})
            contact_account[c.id] = c.account_id
    customers = {c.customer_id: c for c in session.scalars(select(InventoryCustomer))}
    old_ids = _old_client_ids(session, settings, today)
    out: list[InvoiceIn] = []
    for inv in session.scalars(select(Invoice).where(Invoice.deleted.is_(False))):
        if not is_collectible(inv.balance, inv.total, inv.status, False, settings.min_balance_pct):
            continue
        cust = customers.get(inv.customer_id or "")
        account_id = None
        if cust:
            account_id = cust.zcrm_account_id or contact_account.get(cust.zcrm_contact_id or "")
        own = accounts_db.get(account_id or "")
        company = (own.parent_account or own.name) if own else (inv.customer_name or "")
        due = rule_due_date(inv.invoice_date, inv.due_date, counter_date(inv.raw))
        out.append(
            InvoiceIn(
                number=inv.invoice_number or inv.invoice_id,
                balance=float(inv.balance or 0),
                due_date=inv.due_date or "",
                rule_due_date=due or "",
                customer_id=inv.customer_id or "",
                customer_name=inv.customer_name or "",
                account_id=account_id,
                salesperson=inv.salesperson_name or "",
                old_company_key=company.strip().lower(),
                old_client_id=old_ids.get(inv.invoice_number or "", ""),
                counter_date=counter_date(inv.raw),
                credit_terms=(cust.payment_terms_label or "") if cust else "",
            )
        )
    return out, accounts, contacts_by_account
