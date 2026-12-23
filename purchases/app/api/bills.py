"""New Bill and Edit Bill for the Finance Hub (drafts only). Saving needs a login that may save and a person pressing Save.

GET  /v1/purchases/bills/saving           is saving turned on (no Zoho calls)
GET  /v1/purchases/bills/lookup/{kind}    vendors or items by name, for the form (no Zoho calls)
GET  /v1/purchases/bills/form-options     what the form offers (no Zoho calls)
GET  /v1/purchases/bills/{id}/form        a draft filled into the form (no Zoho calls)
POST /v1/purchases/bills                  create a draft
PUT  /v1/purchases/bills/{id}             save changes to a draft
"""

from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.bill_form import BASE_CURRENCY, BillForm, cannot_edit
from app.bill_save import BillSaver, Person, SaveProblem, lock_reason
from app.config import Settings, get_settings
from app.db import get_session
from app.models import Account, Bill, Item, PaymentTerm, Tax, Vendor
from app.security import acting_user, require_service
from app.zoho_bill_writer import BillWriter, NotSent
from app.zoho_books import ZohoBooksClient, ZohoBooksError

router = APIRouter(prefix="/v1/purchases/bills", tags=["bills"], dependencies=[Depends(require_service)])
HTTP = {
    "refused": 422,
    "duplicate": 409,
    "conflict": 409,
    "busy": 409,
    "locked": 423,
    "not_sent": 503,
    "unclear": 504,
}
RECENT = 500  # bills looked through for branches, tags and withholding taxes


def off_reason(session: Session, s: Settings) -> str | None:
    if not s.bill_writes_enabled:
        return "Creating and editing bills in the Finance Hub is not turned on yet."
    if not s.zoho_bills_refresh_token.strip():
        return "The Zoho key for draft bills is not set yet."
    return lock_reason(session)


@router.get("/saving")
def saving(session: Session = Depends(get_session), s: Settings = Depends(get_settings)) -> dict[str, Any]:
    reason = off_reason(session, s)
    return {"enabled": reason is None, "reason": reason}


@router.get("/lookup/{kind}")
def lookup(
    kind: Literal["vendors", "items"],
    q: str = Query(default="", max_length=80),
    session: Session = Depends(get_session),
    s: Settings = Depends(get_settings),
) -> dict[str, Any]:
    q = q.strip()
    if kind == "vendors":
        rows = session.scalars(
            select(Vendor)
            .where(Vendor.zoho_org_id == s.zoho_org_id, Vendor.deleted_in_zoho.is_(False))
            .where(or_(Vendor.status.is_(None), Vendor.status != "inactive"))
            .where(or_(Vendor.contact_name.icontains(q, autoescape=True),
                       Vendor.company_name.icontains(q, autoescape=True)))
            .order_by(Vendor.contact_name, Vendor.id)
            .limit(30)
        )  # fmt: skip
        return {"items": [_vendor(v) for v in rows]}
    found = session.scalars(
        select(Item)
        .where(Item.zoho_org_id == s.zoho_org_id, Item.deleted_in_zoho.is_(False))
        .where(or_(Item.status.is_(None), Item.status != "inactive"))
        .where(or_(Item.name.icontains(q, autoescape=True), Item.sku.icontains(q, autoescape=True)))
        .order_by(Item.name, Item.id)
        .limit(30)
    )
    return {
        "items": [
            {
                "id": i.id,
                "name": i.name,
                "sku": i.sku,
                "unit": i.unit,
                "description": (i.raw or {}).get("purchase_description") or "",
                "rate": str(i.purchase_rate) if i.purchase_rate is not None else None,
                "account_id": i.purchase_account_id,
                "tax_id": i.purchase_tax_id,
            }
            for i in found
        ]
    }


def _vendor(v: Vendor) -> dict[str, Any]:
    a = (v.raw or {}).get("billing_address") or {}
    street = [a.get("attention"), a.get("address"), a.get("street2")]
    return {
        "id": v.id,
        "name": v.contact_name,
        "currency": v.currency_code or BASE_CURRENCY,
        "payment_terms": v.payment_terms,
        "payment_terms_label": v.payment_terms_label,
        "address": [str(x) for x in (*street, a.get("city"), a.get("zip"), a.get("country")) if x],
    }


@router.get("/form-options")
def form_options(
    session: Session = Depends(get_session), s: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Branches, tags and withholding taxes have no list in our copy, so they are read from the latest bills."""
    branches: dict[str, dict[str, Any]] = {}
    tags: dict[str, dict[str, Any]] = {}
    tds: dict[str, dict[str, Any]] = {}
    fields: dict[str, dict[str, Any]] = {}
    raws = session.scalars(
        select(Bill.raw)
        .where(Bill.zoho_org_id == s.zoho_org_id, Bill.deleted_in_zoho.is_(False))
        .order_by(Bill.zoho_last_modified.desc().nulls_last())
        .limit(RECENT)
    )
    for raw in raws:
        raw = raw or {}
        loc, name = (
            raw.get("location_id") or raw.get("branch_id"),
            raw.get("location_name") or raw.get("branch_name"),
        )
        if loc and name:
            b = branches.setdefault(str(loc), {"id": str(loc), "name": name, "used": 0})
            b["used"] += 1
        for f in raw.get("custom_fields") or []:
            if (
                f.get("data_type") == "check_box"
                and f.get("is_active", True)
                and f.get("index")
                and f.get("label")
            ):
                fields.setdefault(str(f["index"]), {"index": str(f["index"]), "label": f.get("label")})
        for li in raw.get("line_items") or []:
            if li.get("tds_tax_id") and li.get("tds_tax_name"):
                tds.setdefault(
                    str(li["tds_tax_id"]),
                    {
                        "id": str(li["tds_tax_id"]),
                        "name": li["tds_tax_name"],
                        "percentage": li.get("tds_tax_percentage"),
                    },
                )
            for t in li.get("tags") or []:
                if not all(t.get(k) for k in ("tag_id", "tag_name", "tag_option_id", "tag_option_name")):
                    continue
                tag = tags.setdefault(
                    str(t["tag_id"]),
                    {"id": str(t["tag_id"]), "name": t.get("tag_name"), "required": False, "options": {}},
                )
                tag["required"] = tag["required"] or bool(t.get("is_tag_mandatory"))
                tag["options"].setdefault(str(t["tag_option_id"]), t.get("tag_option_name"))
    live = lambda m: (m.zoho_org_id == s.zoho_org_id, m.deleted_in_zoho.is_(False))  # noqa: E731
    active = lambda m: (m.status.is_(None)) | (m.status != "inactive")  # noqa: E731
    return {
        "currency": BASE_CURRENCY,
        "branches": sorted(branches.values(), key=lambda b: -b["used"]),
        "custom_fields": [fields[k] for k in sorted(fields, key=int)],
        "tds_taxes": sorted(tds.values(), key=lambda t: str(t["name"])),
        "tags": [
            {**t, "options": [{"id": k, "name": v} for k, v in sorted(t["options"].items(), key=lambda x: str(x[1]))]}
            for t in sorted(tags.values(), key=lambda t: str(t["id"]))
        ],
        "accounts": [
            {"id": a.id, "name": a.account_name, "code": a.account_code, "type": a.account_type}
            for a in session.scalars(select(Account).where(*live(Account), active(Account)).order_by(Account.account_name))
        ],
        "taxes": [
            {"id": t.id, "name": t.tax_name, "percentage": str(t.tax_percentage or 0)}
            for t in session.scalars(select(Tax).where(*live(Tax), active(Tax)).order_by(Tax.tax_name))
        ],
        "payment_terms": [
            {"days": p.payment_terms, "label": p.payment_terms_label}
            for p in session.scalars(select(PaymentTerm).where(*live(PaymentTerm)).order_by(PaymentTerm.payment_terms))
        ],
    }  # fmt: skip


@router.get("/{bill_id}/form")
def bill_form(bill_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    bill = session.get(Bill, bill_id)
    if bill is None or bill.deleted_in_zoho:
        raise HTTPException(status_code=404, detail="not found")
    raw = bill.raw or {}
    reason = cannot_edit(raw)
    vendor = session.get(Vendor, bill.vendor_id) if bill.vendor_id else None
    if not reason and vendor is None:
        reason = "This bill's vendor has not been copied from Zoho Books yet. Edit it in Zoho Books."

    def ours(model: Any) -> dict[str, int]:
        return dict(
            session.execute(
                select(model.zoho_id, model.id).where(model.zoho_org_id == bill.zoho_org_id)
            ).all()
        )

    accounts, taxes = ours(Account), ours(Tax)
    wanted = {str(li.get("item_id")) for li in raw.get("line_items") or [] if li.get("item_id")}
    items = {i.zoho_id: i for i in session.scalars(select(Item).where(Item.zoho_id.in_(wanted)))}
    lines = []
    for li in sorted(raw.get("line_items") or [], key=lambda x: int(x.get("item_order") or 0)):
        item = items.get(str(li.get("item_id") or ""))
        missing = (
            (li.get("item_id") and item is None)
            or (li.get("account_id") and str(li["account_id"]) not in accounts)
            or (li.get("tax_id") and str(li["tax_id"]) not in taxes)
        )
        if missing and not reason:
            reason = (
                "An item, account or tax on this bill has not been copied from Zoho Books yet. Edit it there."
            )
        lines.append(
            {
                "line_item_id": str(li.get("line_item_id") or "") or None,
                "item_id": item.id if item else None,
                "item_name": li.get("name") or (item.name if item else None),
                "unit": li.get("unit") or (item.unit if item else None),
                "description": li.get("description") or "",
                "account_id": accounts.get(str(li.get("account_id") or "")),
                "quantity": str(li.get("quantity") or 0),
                "rate": str(li.get("rate") or 0),
                "tax_id": taxes.get(str(li.get("tax_id") or "")),
                "tds_tax_id": str(li.get("tds_tax_id") or "") or None,
                "tags": {
                    str(t["tag_id"]): str(t["tag_option_id"])
                    for t in li.get("tags") or []
                    if t.get("tag_option_id")
                },
            }
        )
    return {
        "bill_id": bill.id,
        "editable": reason is None,
        "reason": reason,
        "expected_modified": raw.get("last_modified_time"),
        "vendor": _vendor(vendor) if vendor else None,
        "branch_id": str(raw.get("location_id") or raw.get("branch_id") or ""),
        "bill_number": raw.get("bill_number") or "",
        "reference_number": raw.get("reference_number") or "",
        "date": raw.get("date"),
        "posting_date": raw.get("txn_value_date") or raw.get("date"),
        "due_date": raw.get("due_date"),
        "payment_terms": raw.get("payment_terms"),
        "payment_terms_label": raw.get("payment_terms_label") or "",
        "is_inclusive_tax": bool(raw.get("is_inclusive_tax")),
        "adjustment": str(raw.get("adjustment") or 0),
        "adjustment_description": raw.get("adjustment_description") or "",
        "notes": raw.get("notes") or "",
        "custom_fields": {
            str(f["index"]): str(f.get("value")).lower() == "true"
            for f in raw.get("custom_fields") or []
            if f.get("index") is not None and str(f.get("value")).lower() in ("true", "false")
        },
        "lines": lines,
    }  # fmt: skip


def get_http() -> httpx.Client | None:
    return None  # replaced in tests


def get_saver(
    session: Session = Depends(get_session),
    s: Settings = Depends(get_settings),
    name: str = Depends(acting_user),
    x_acting_login: str = Header(default=""),
    http: httpx.Client | None = Depends(get_http),
) -> BillSaver:
    reason = off_reason(session, s)
    if reason:
        raise SaveProblem("locked", reason)
    from app.gate import get_gate

    try:
        return BillSaver(
            session,
            ZohoBooksClient(s, get_gate(), http),
            BillWriter(s, get_gate(), http),
            s.zoho_org_id,
            Person(name, x_acting_login[:80]),
        )
    except (ZohoBooksError, NotSent, RuntimeError) as exc:
        raise SaveProblem("not_sent", f"Not saved: {exc}") from exc


def _answer(saver: BillSaver, saved: Any) -> dict[str, Any]:
    b = saved.row
    return {
        "saved": True,
        "id": b.id,
        "bill_number": b.bill_number,
        "status": b.status,
        "total": str(b.total) if b.total is not None else None,
        "not_kept": saved.warnings,
        "repeated": saved.repeated,
    }


@router.post("")
def create_bill(form: BillForm, saver: BillSaver = Depends(get_saver)) -> dict[str, Any]:
    return _answer(saver, saver.create(form))


@router.put("/{bill_id}")
def edit_bill(bill_id: int, form: BillForm, saver: BillSaver = Depends(get_saver)) -> dict[str, Any]:
    bill = saver.s.get(Bill, bill_id)
    if bill is None or bill.deleted_in_zoho:
        raise HTTPException(status_code=404, detail="not found")
    return _answer(saver, saver.edit(bill, form))


def save_problem(_: Any, exc: SaveProblem) -> JSONResponse:
    return JSONResponse({"detail": exc.message, "code": exc.code}, status_code=HTTP[exc.code])
