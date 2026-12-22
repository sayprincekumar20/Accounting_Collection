"""Read ONE record fresh from Zoho Books and save it (webhook events, manual 'sync now'). Read only."""

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.sync.common import ts, upsert
from app.sync.importer import _links
from app.sync.reference import Ctx
from app.sync.specs import SPECS
from app.zoho_books import ZohoBooksClient, ZohoBooksError

# Modules Zoho Workflow Rules can tell us about, with the key of the single-record answer.
SINGLE_KEY = {
    "vendors": "contact",
    "items": "item",
    "purchase_orders": "purchaseorder",
    "purchase_receives": "purchasereceive",
    "bills": "bill",
    "vendor_payments": "vendorpayment",
    "vendor_credits": "vendor_credit",
    "expenses": "expense",
    "recurring_expenses": "recurring_expense",
    "recurring_bills": "recurring_bill",
}
# Keys a webhook's Default Payload must carry to be saved as it is (besides the id and last_modified_time): the
# documents' lines and the payment's bill allocations. Without them the record is read from the API instead.
FULL_KEYS = {
    "purchase_orders": ("line_items",),
    "purchase_receives": ("line_items",),
    "bills": ("line_items",),
    "vendor_payments": ("bills",),
    "vendor_credits": ("line_items",),
    "recurring_bills": ("line_items",),
    "vendors": ("contact_persons",),
}


def full_record(module: str, zoho_id: str, rec: Any) -> bool:
    """Is this webhook record the whole record (the same as Zoho's API answer), so it can be saved without a read?"""
    if not isinstance(rec, dict):
        return False
    if str(rec.get(SPECS[module].id_field) or "") != zoho_id or not rec.get("last_modified_time"):
        return False
    return all(isinstance(rec.get(k), list) for k in FULL_KEYS.get(module, ()))


GONE = ("not found in zoho", "does not exist", "has been deleted")


def refresh_record(
    session: Session,
    client: ZohoBooksClient,
    module: str,
    zoho_id: str,
    org: str,
    priority: str = "essential",
) -> tuple[str, dict[str, Any]]:
    """Returns (created | updated | unchanged | deleted, the record as read). Raises ZohoBooksError on other errors."""
    spec = SPECS[module]
    try:
        body = client.get(f"{spec.path}/{zoho_id}", None, priority)
    except ZohoBooksError as exc:
        if any(g in str(exc).lower() for g in GONE):
            row = session.scalar(
                select(spec.model).where(spec.model.zoho_org_id == org, spec.model.zoho_id == zoho_id)
            )
            if row is not None and not row.deleted_in_zoho:
                row.deleted_in_zoho = True
            return "deleted", {}
        raise
    rec = body.get(SINGLE_KEY[module]) or {}
    return save_record(session, module, zoho_id, rec, org), rec


def save_record(session: Session, module: str, zoho_id: str, rec: dict[str, Any], org: str) -> str:
    """Save one full Zoho record (read from the API, or the whole record Zoho sent in a webhook). Newer-wins."""
    spec = SPECS[module]
    now = dt.datetime.now(dt.UTC)
    ctx = Ctx(session=session, org=org, now=now, links=_links(session, org))
    state, row = upsert(
        session, spec.model, org, zoho_id, ts(rec.get("last_modified_time")), spec.fields(rec, ctx), rec, now
    )
    if spec.children and state != "unchanged":
        spec.children(ctx, row, rec)
    return state
