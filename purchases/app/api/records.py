"""Read-only API over purchases_db for the Finance Hub's Purchases pages. Never calls Zoho.

    GET /v1/purchases/{module}            list: q, status, vendor_id, date_from, date_to, sort, page, per_page
    GET /v1/purchases/{module}/{id}       one record with its lines, related documents and vendor
    GET /v1/purchases/vendors/{id}/transactions

Money is returned as strings ("1500.50") so no cents are lost; the page formats them. `raw` is never returned.
Records deleted in Zoho are hidden unless include_deleted=true.
"""

import datetime as dt
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.api.zoho_view import bill_related, detail_extras, line_extras, list_extras
from app.bill_form import cannot_edit
from app.db import get_session
from app.models import (
    Account,
    AuditLog,
    Bill,
    BillPurchaseOrder,
    CreditBill,
    Currency,
    Expense,
    Item,
    LineItem,
    PaymentBill,
    PaymentTerm,
    PurchaseOrder,
    PurchaseReceive,
    RecurringBill,
    RecurringExpense,
    Tax,
    Vendor,
    VendorAddress,
    VendorBankAccount,
    VendorContact,
    VendorCredit,
    VendorPayment,
)
from app.security import require_service

router = APIRouter(prefix="/v1/purchases", tags=["records"], dependencies=[Depends(require_service)])

# module -> (model, searchable columns, default sort column, line parent_type or None)
MODULES: dict[str, tuple[Any, tuple[str, ...], str, str | None]] = {
    "vendors": (Vendor, ("contact_name", "company_name", "vendor_display_name", "email", "tax_reg_no"), "contact_name", None),
    "items": (Item, ("name", "sku"), "name", None),
    "accounts": (Account, ("account_name", "account_code"), "account_name", None),
    "taxes": (Tax, ("tax_name",), "tax_name", None),
    "payment_terms": (PaymentTerm, ("payment_terms_label",), "payment_terms", None),
    "currencies": (Currency, ("currency_code", "currency_name"), "currency_code", None),
    "purchase_orders": (PurchaseOrder, ("purchaseorder_number", "reference_number"), "-date", "purchase_order"),
    "purchase_receives": (PurchaseReceive, ("purchasereceive_number", "purchaseorder_number"), "-date", "purchase_receive"),
    "bills": (Bill, ("bill_number", "reference_number"), "-created_time", "bill"),
    "vendor_payments": (VendorPayment, ("payment_number", "reference_number"), "-date", None),
    "vendor_credits": (VendorCredit, ("vendor_credit_number", "reference_number"), "-date", "vendor_credit"),
    "expenses": (Expense, ("reference_number", "description", "customer_name"), "-date", "expense"),
    "recurring_expenses": (RecurringExpense, ("recurrence_name",), "recurrence_name", "recurring_expense"),
    "recurring_bills": (RecurringBill, ("recurrence_name",), "recurrence_name", "recurring_bill"),
}  # fmt: skip
HIDDEN = {"raw", "zoho_org_id"}


def today_manila() -> dt.date:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()


def sort_expr(model: Any, name: str) -> Any:
    """Zoho's "Sort by" choices, some of which are not columns: created time, posting date, vendor name."""
    cols = model.__table__.columns
    if name in cols and name not in HIDDEN:
        return getattr(model, name)
    if name == "created_time" and "raw" in cols:
        return model.raw["created_time"].astext
    if name == "transaction_posting_date" and model is Bill:
        return func.coalesce(func.nullif(model.raw["txn_value_date"].astext, ""), cast(model.date, String))
    if name == "vendor_name" and "vendor_id" in cols:
        ours = select(Vendor.contact_name).where(Vendor.id == model.vendor_id).scalar_subquery()
        return func.coalesce(ours, model.raw["vendor_name"].astext)
    raise HTTPException(status_code=400, detail=f"cannot sort by {name}")


def bill_view(status: str) -> Any:
    """Zoho's bill views. A bill turns overdue as the days pass, without an edit in Zoho (so without a webhook):
    Open, Overdue and Unpaid are worked out from the due date and balance, not from the stored word."""
    owed = Bill.status.notin_(("paid", "void", "draft", "pending_approval")) & (Bill.balance > 0)
    late = Bill.due_date < today_manila()
    if status == "unpaid":
        return owed
    if status == "overdue":
        return owed & late
    if status == "open":
        return owed & (Bill.status != "partially_paid") & or_(Bill.due_date.is_(None), ~late)
    return Bill.status == status


def plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    return v


def row_dict(row: Any) -> dict[str, Any]:
    return {c.key: plain(getattr(row, c.key)) for c in row.__table__.columns if c.key not in HIDDEN}


def module_or_404(module: str):
    if module not in MODULES:
        raise HTTPException(status_code=404, detail=f"unknown module: {module}")
    return MODULES[module]


def vendor_names(session: Session, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(session.execute(select(Vendor.id, Vendor.contact_name).where(Vendor.id.in_(ids))).all())


@router.get("/summary/bills")
def bills_summary(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Zoho's bar above the bills list: total outstanding payables, due today, due within 30 days (today's bills
    are in it too, as in Zoho), overdue."""
    today = today_manila()
    open_ = select(Bill).where(
        Bill.deleted_in_zoho.is_(False),
        Bill.status.notin_(("paid", "void", "draft")),
        Bill.balance > 0,
    )
    total = today_due = within_30 = overdue = Decimal("0")
    for b in session.scalars(open_):
        bal = b.balance or Decimal("0")
        total += bal
        if b.due_date is None:
            continue
        if b.due_date == today:
            today_due += bal
        if b.due_date < today:
            overdue += bal
        elif b.due_date <= today + dt.timedelta(days=30):
            within_30 += bal
    return {
        "total_outstanding": plain(total),
        "due_today": plain(today_due),
        "due_within_30_days": plain(within_30),
        "overdue": plain(overdue),
    }


@router.get("/{module}")
def list_records(
    module: str,
    q: str | None = None,
    status: str | None = None,
    vendor_id: int | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    sort: str | None = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    include_deleted: bool = False,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    model, searchable, default_sort, _ = module_or_404(module)
    cols = model.__table__.columns
    stmt: Select = select(model)
    if not include_deleted:
        stmt = stmt.where(model.deleted_in_zoho.is_(False))
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds = [cast(getattr(model, c), String).ilike(like) for c in searchable]
        if "vendor_id" in cols and model is not Vendor:
            conds.append(model.vendor_id.in_(select(Vendor.id).where(Vendor.contact_name.ilike(like))))
            conds.append(model.raw["vendor_name"].astext.ilike(like))
        stmt = stmt.where(or_(*conds))
    if status and "status" in cols:
        stmt = stmt.where(bill_view(status) if model is Bill else model.status == status)
    if vendor_id is not None and "vendor_id" in cols:
        stmt = stmt.where(model.vendor_id == vendor_id)
    if "date" in cols:
        if date_from:
            stmt = stmt.where(model.date >= date_from)
        if date_to:
            stmt = stmt.where(model.date <= date_to)
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    key = (sort or default_sort).strip()
    desc = key.startswith("-")
    name = key.lstrip("-")
    col = sort_expr(model, name)
    stmt = stmt.order_by(col.desc().nulls_last() if desc else col.asc().nulls_last(), model.id.desc())
    rows = list(session.scalars(stmt.offset((page - 1) * per_page).limit(per_page)))
    names = (
        vendor_names(session, {getattr(r, "vendor_id", None) for r in rows}) if "vendor_id" in cols else {}
    )
    acct_cols = [c for c in ("account_id", "paid_through_account_id", "purchase_account_id") if c in cols]
    acct_ids = {getattr(r, c) for r in rows for c in acct_cols if getattr(r, c)}
    accounts = (
        dict(session.execute(select(Account.id, Account.account_name).where(Account.id.in_(acct_ids))).all())
        if acct_ids
        else {}
    )
    items = []
    for r in rows:
        d = row_dict(r)
        if "vendor_id" in cols:
            # the name written on the document itself, while its vendor is not imported yet
            d["vendor_name"] = names.get(r.vendor_id) or (r.raw or {}).get("vendor_name")
        for c in acct_cols:
            d[c.removesuffix("_id") + "_name"] = accounts.get(getattr(r, c))
        d.update(list_extras(module, r))
        items.append(d)
    statuses = []
    if "status" in cols:
        statuses = [
            {"status": s, "count": n}
            for s, n in session.execute(
                select(model.status, func.count())
                .where(model.deleted_in_zoho.is_(False))
                .group_by(model.status)
            ).all()
        ]
    return {
        "module": module,
        "total": total,
        "page": page,
        "per_page": per_page,
        "items": items,
        "statuses": statuses,
    }


def lines_of(session: Session, parent_type: str, parent_id: int) -> list[dict[str, Any]]:
    rows = list(
        session.scalars(
            select(LineItem)
            .where(LineItem.parent_type == parent_type, LineItem.parent_id == parent_id)
            .order_by(LineItem.item_order, LineItem.id)
        )
    )
    taxes = dict(session.execute(select(Tax.id, Tax.tax_name)).all()) if rows else {}
    accounts = {}
    if rows:
        ids = {r.account_id for r in rows if r.account_id}
        accounts = dict(
            session.execute(select(Account.id, Account.account_name).where(Account.id.in_(ids))).all()
        )
    out = []
    for r in rows:
        d = {c.key: plain(getattr(r, c.key)) for c in r.__table__.columns}
        d["tax_name"] = taxes.get(r.tax_id)
        d["account_name"] = accounts.get(r.account_id)
        out.append(d)
    return out


def doc_ref(row: Any, number_field: str) -> dict[str, Any]:
    return {
        "id": row.id,
        "number": getattr(row, number_field),
        "date": plain(row.date),
        "status": getattr(row, "status", None),
        "total": plain(
            getattr(row, "total", None)
            or getattr(row, "amount", None)
            or getattr(row, "quantity_total", None)
        ),
    }


def with_account(line: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Zoho's own account name only where our chart of accounts has none."""
    name = line.get("account_name") or extra.get("account_name")
    return {**extra, "account_name": name}


def merge_refs(ours: list[dict[str, Any]], from_zoho: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Our copies (they can be opened here) first; then those only named on the Zoho record (id None: not imported)."""
    have = {r["zoho_id"] for r in ours}
    extra = [{"id": None, "total": None, **r} for r in from_zoho if r["zoho_id"] and r["zoho_id"] not in have]
    return ours + extra


@router.get("/{module}/{record_id}")
def get_record(module: str, record_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    model, _, _, line_type = module_or_404(module)
    row = session.get(model, record_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not found")
    rec = {**row_dict(row), **detail_extras(module, row)}
    for c in ("account_id", "paid_through_account_id", "purchase_account_id"):
        if getattr(row, c, None):
            acct = session.get(Account, getattr(row, c))
            rec[c.removesuffix("_id") + "_name"] = acct.account_name if acct else None
    out: dict[str, Any] = {"module": module, "record": rec}
    if hasattr(row, "vendor_id"):
        v = session.get(Vendor, row.vendor_id) if row.vendor_id else None
        out["vendor"] = {"id": v.id, "name": v.contact_name, "email": v.email} if v else None
        if v is None and (row.raw or {}).get("vendor_name"):
            out["vendor"] = {"id": None, "name": row.raw["vendor_name"], "email": None}
    if line_type:
        extra = line_extras(row.raw or {})
        out["lines"] = [
            {**ln, **with_account(ln, extra.get(str(ln.get("zoho_line_item_id")), {}))}
            for ln in lines_of(session, line_type, row.id)
        ]
    if module == "vendors":
        out["contacts"] = [
            row_dict(c)
            for c in session.scalars(select(VendorContact).where(VendorContact.vendor_id == row.id))
        ]
        out["addresses"] = [
            row_dict(a)
            for a in session.scalars(select(VendorAddress).where(VendorAddress.vendor_id == row.id))
        ]
        out["bank_accounts"] = [row_dict(b) for b in session.scalars(select(VendorBankAccount).where(VendorBankAccount.vendor_id == row.id))]  # fmt: skip
    if module == "purchase_orders":
        bills = session.scalars(
            select(Bill).join(BillPurchaseOrder, BillPurchaseOrder.bill_id == Bill.id)
            .where(BillPurchaseOrder.purchaseorder_id == row.id)
        )  # fmt: skip
        out["bills"] = [doc_ref(b, "bill_number") for b in bills]
        receives = session.scalars(select(PurchaseReceive).where(PurchaseReceive.purchaseorder_id == row.id))
        out["receives"] = [doc_ref(x, "purchasereceive_number") for x in receives]
    if module == "purchase_receives" and row.purchaseorder_id:
        po = session.get(PurchaseOrder, row.purchaseorder_id)
        out["purchase_orders"] = [doc_ref(po, "purchaseorder_number")] if po else []
    if module == "bills":
        pos = session.scalars(
            select(PurchaseOrder).join(BillPurchaseOrder, BillPurchaseOrder.purchaseorder_id == PurchaseOrder.id)
            .where(BillPurchaseOrder.bill_id == row.id)
        )  # fmt: skip
        raw_payments, raw_orders = bill_related(row.raw or {})
        out["purchase_orders"] = merge_refs(
            [{**doc_ref(p, "purchaseorder_number"), "zoho_id": p.zoho_id} for p in pos], raw_orders
        )
        payments = [
            {
                **doc_ref(p, "payment_number"),
                "zoho_id": p.zoho_id,
                "status": "paid",
                "reference_number": p.reference_number,
                "payment_mode": p.payment_mode,
                "amount_applied": plain(pb.amount_applied),
            }
            for pb, p in session.execute(
                select(PaymentBill, VendorPayment).join(VendorPayment, PaymentBill.payment_id == VendorPayment.id)
                .where(PaymentBill.bill_id == row.id)
            ).all()
        ]  # fmt: skip
        out["payments"] = merge_refs(payments, raw_payments)
        out["edit_reason"] = cannot_edit(row.raw or {})  # None: a draft the Finance Hub can edit
        out["hub_history"] = [
            {
                "at": plain(a.at),
                "by": a.actor,
                "action": a.action,
                "changes": (a.detail or {}).get("changes") or [],
            }
            for a in session.scalars(
                select(AuditLog)
                .where(AuditLog.subject_type == "bill", AuditLog.subject_id == row.zoho_id)
                .order_by(AuditLog.id)
            )
        ]
        out["credits"] = [
            {**doc_ref(c, "vendor_credit_number"), "amount_applied": plain(cb.amount_applied)}
            for cb, c in session.execute(
                select(CreditBill, VendorCredit).join(VendorCredit, CreditBill.vendor_credit_id == VendorCredit.id)
                .where(CreditBill.bill_id == row.id)
            ).all()
        ]  # fmt: skip
    if module in ("vendor_payments", "vendor_credits"):
        link, key = (
            (PaymentBill, "payment_id") if module == "vendor_payments" else (CreditBill, "vendor_credit_id")
        )
        out["bills"] = [
            {**doc_ref(b, "bill_number"), "amount_applied": plain(lk.amount_applied)}
            for lk, b in session.execute(
                select(link, Bill).join(Bill, link.bill_id == Bill.id).where(getattr(link, key) == row.id)
            ).all()
        ]
    out["synced_at"] = plain(getattr(row, "synced_at", None))
    return out


@router.get("/vendors/{vendor_id}/transactions")
def vendor_transactions(vendor_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    v = session.get(Vendor, vendor_id)
    if v is None:
        raise HTTPException(status_code=404, detail="not found")
    out: dict[str, Any] = {"vendor": row_dict(v), "modules": {}}
    for module, number in (
        ("purchase_orders", "purchaseorder_number"),
        ("bills", "bill_number"),
        ("vendor_payments", "payment_number"),
        ("vendor_credits", "vendor_credit_number"),
        ("expenses", "reference_number"),
    ):
        model = MODULES[module][0]
        base = select(model).where(model.vendor_id == vendor_id, model.deleted_in_zoho.is_(False))
        count = session.scalar(select(func.count()).select_from(base.subquery()))
        recent = session.scalars(base.order_by(model.date.desc().nulls_last()).limit(10))
        out["modules"][module] = {"count": count, "recent": [doc_ref(r, number) for r in recent]}
    open_bills = select(func.coalesce(func.sum(Bill.balance), 0)).where(
        Bill.vendor_id == vendor_id,
        Bill.deleted_in_zoho.is_(False),
        Bill.status.notin_(("void", "draft", "paid")),
    )
    out["open_bills_balance"] = plain(session.scalar(open_bills))
    return out
