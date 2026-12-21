"""Mapping of the eight Purchases document modules from Zoho Books API v3.

Each document is read from its detail (one Zoho call per document) because the lists carry no lines or allocations.
Lines, payment allocations, credit allocations and bill-to-PO links are replaced as a whole set with their parent.
Field names not mapped stay in `raw`; `remap <module>` rebuilds columns AND children from `raw` with no Zoho calls.
"""

from typing import Any

from sqlalchemy import delete

from app.models import (
    Bill,
    BillPurchaseOrder,
    CreditBill,
    Expense,
    LineItem,
    PaymentBill,
    PurchaseOrder,
    PurchaseReceive,
    RecurringBill,
    RecurringExpense,
    VendorCredit,
    VendorPayment,
)
from app.sync.common import day, integer, num, text
from app.sync.reference import Ctx, Spec, link, status

# Newest first: the most useful documents arrive first, and --since can stop at a date.
NEWEST_FIRST = {"sort_column": "date", "sort_order": "D"}


def money(r: dict[str, Any], *keys: str):
    for k in keys:
        if r.get(k) not in (None, ""):
            return num(r.get(k))
    return None


def replace_lines(ctx: Ctx, parent_type: str, parent_id: int, lines: list[dict[str, Any]]) -> None:
    s = ctx.session
    s.execute(delete(LineItem).where(LineItem.parent_type == parent_type, LineItem.parent_id == parent_id))
    for i, li in enumerate(lines or []):
        s.add(
            LineItem(
                parent_type=parent_type,
                parent_id=parent_id,
                zoho_line_item_id=text(li.get("line_item_id"), 40),
                item_order=integer(li.get("item_order")) if li.get("item_order") is not None else i,
                item_id=link(ctx, "items", li.get("item_id")),
                account_id=link(ctx, "accounts", li.get("account_id")),
                name=text(li.get("name") or li.get("item_name"), 300),
                description=text(li.get("description")),
                quantity=num(li.get("quantity")),
                unit=text(li.get("unit"), 40),
                rate=num(li.get("rate") if li.get("rate") is not None else li.get("amount")),
                discount=num(
                    li.get("discount_amount") if li.get("discount_amount") is not None else li.get("discount")
                ),
                tax_id=link(ctx, "taxes", li.get("tax_id")),
                tax_percentage=num(li.get("tax_percentage")),
                item_total=money(li, "item_total", "amount"),
                quantity_billed=num(li.get("quantity_billed")),
                quantity_received=num(li.get("quantity_received")),
            )
        )


def common_doc(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        "vendor_id": link(ctx, "vendors", r.get("vendor_id")),
        "date": day(r.get("date")),
        "reference_number": text(r.get("reference_number"), 100),
        "currency_code": text(r.get("currency_code"), 10),
        "exchange_rate": num(r.get("exchange_rate")),
    }


# Purchase orders


def po_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        **common_doc(r, ctx),
        "purchaseorder_number": text(r.get("purchaseorder_number"), 60),
        "delivery_date": day(r.get("delivery_date")),
        "status": status(r),
        "billed_status": text(r.get("billed_status"), 30),
        "received_status": text(r.get("received_status") or r.get("receive_status"), 30),
        "sub_total": money(r, "sub_total"),
        "tax_total": money(r, "tax_total"),
        "total": money(r, "total"),
        "delivery_address": r.get("delivery_address")
        if isinstance(r.get("delivery_address"), dict)
        else None,
        "notes": text(r.get("notes")),
        "terms": text(r.get("terms")),
    }


def po_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    replace_lines(ctx, "purchase_order", row.id, r.get("line_items") or [])


# Purchase receives


def receive_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    lines = r.get("line_items") or []
    qty = (
        sum((num(li.get("quantity")) or 0) for li in lines)
        if lines
        else num(r.get("quantity") or r.get("total_quantity"))
    )
    return {
        "purchasereceive_number": text(r.get("receive_number") or r.get("purchasereceive_number"), 60),
        "purchaseorder_id": link(ctx, "purchase_orders", r.get("purchaseorder_id")),
        "purchaseorder_number": text(r.get("purchaseorder_number"), 60),
        "vendor_id": link(ctx, "vendors", r.get("vendor_id")),
        "date": day(r.get("date")),
        "status": status(r),
        "billed_status": text(r.get("billed_status") or r.get("bill_status"), 30),
        "quantity_total": qty,
        "notes": text(r.get("notes")),
    }


def receive_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    replace_lines(ctx, "purchase_receive", row.id, r.get("line_items") or [])


# Bills


def bill_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        **common_doc(r, ctx),
        "bill_number": text(r.get("bill_number"), 60),
        "due_date": day(r.get("due_date")),
        "status": status(r),
        "sub_total": money(r, "sub_total"),
        "tax_total": money(r, "tax_total"),
        "adjustment": money(r, "adjustment"),
        "total": money(r, "total"),
        "balance": money(r, "balance"),
        "notes": text(r.get("notes")),
        "terms": text(r.get("terms")),
    }


def bill_po_ids(r: dict[str, Any]) -> list[str]:
    ids = [str(x) for x in (r.get("purchaseorder_ids") or []) if x]
    ids += [
        str(p.get("purchaseorder_id")) for p in (r.get("purchaseorders") or []) if p.get("purchaseorder_id")
    ]
    if r.get("purchaseorder_id"):
        ids.append(str(r["purchaseorder_id"]))
    return sorted(set(ids))


def bill_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    s = ctx.session
    replace_lines(ctx, "bill", row.id, r.get("line_items") or [])
    s.execute(delete(BillPurchaseOrder).where(BillPurchaseOrder.bill_id == row.id))
    for zid in bill_po_ids(r):
        po = link(ctx, "purchase_orders", zid)
        if po:
            s.add(BillPurchaseOrder(bill_id=row.id, purchaseorder_id=po))


# Expenses


def expense_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        "vendor_id": link(ctx, "vendors", r.get("vendor_id")),
        "date": day(r.get("date")),
        "reference_number": text(r.get("reference_number"), 100),
        "account_id": link(ctx, "accounts", r.get("account_id")),
        "paid_through_account_id": link(ctx, "accounts", r.get("paid_through_account_id")),
        "amount": money(r, "amount", "total"),
        "sub_total": money(r, "sub_total"),
        "tax_id": link(ctx, "taxes", r.get("tax_id")),
        "tax_amount": money(r, "tax_amount"),
        "total": money(r, "total", "amount"),
        "is_billable": bool(r.get("is_billable")),
        "customer_name": text(r.get("customer_name"), 300),
        "description": text(r.get("description")),
        "status": status(r),
    }


def expense_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    replace_lines(ctx, "expense", row.id, r.get("line_items") or [])


# Recurring profiles


def recurring_common(r: dict[str, Any], ctx: Ctx, next_key: str) -> dict[str, Any]:
    return {
        "recurrence_name": text(r.get("recurrence_name"), 200),
        "repeat_every": integer(r.get("repeat_every")),
        "recurrence_frequency": text(r.get("recurrence_frequency"), 20),
        "start_date": day(r.get("start_date")),
        "end_date": day(r.get("end_date")),
        "next_date": day(r.get(next_key) or r.get("next_date")),
        "last_created_date": day(r.get("last_created_date")),
        "vendor_id": link(ctx, "vendors", r.get("vendor_id")),
        "status": status(r),
    }


def rexp_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        **recurring_common(r, ctx, "next_expense_date"),
        "account_id": link(ctx, "accounts", r.get("account_id")),
        "paid_through_account_id": link(ctx, "accounts", r.get("paid_through_account_id")),
        "amount": money(r, "amount", "total"),
    }


def rexp_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    replace_lines(ctx, "recurring_expense", row.id, r.get("line_items") or [])


def rbill_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {**recurring_common(r, ctx, "next_bill_date"), "total": money(r, "total")}


def rbill_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    replace_lines(ctx, "recurring_bill", row.id, r.get("line_items") or [])


# Payments made


def payment_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        **common_doc(r, ctx),
        "payment_number": text(r.get("payment_number"), 60),
        "amount": money(r, "amount"),
        "payment_mode": text(r.get("payment_mode"), 60),
        "paid_through_account_id": link(ctx, "accounts", r.get("paid_through_account_id")),
        "description": text(r.get("description")),
        "unused_amount": money(r, "unused_amount", "balance"),
    }


def payment_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    s = ctx.session
    s.execute(delete(PaymentBill).where(PaymentBill.payment_id == row.id))
    for b in r.get("bills") or []:
        s.add(
            PaymentBill(
                payment_id=row.id,
                bill_id=link(ctx, "bills", b.get("bill_id")),
                zoho_bill_payment_id=text(b.get("bill_payment_id"), 40),
                amount_applied=money(b, "amount_applied", "amount"),
                date=day(b.get("date") or r.get("date")),
            )
        )


# Vendor credits


def credit_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        **common_doc(r, ctx),
        "vendor_credit_number": text(r.get("vendor_credit_number"), 60),
        "status": status(r),
        "sub_total": money(r, "sub_total"),
        "tax_total": money(r, "tax_total"),
        "total": money(r, "total"),
        "balance": money(r, "balance"),
        "notes": text(r.get("notes")),
    }


def credit_children(ctx: Ctx, row: Any, r: dict[str, Any]) -> None:
    s = ctx.session
    replace_lines(ctx, "vendor_credit", row.id, r.get("line_items") or [])
    s.execute(delete(CreditBill).where(CreditBill.vendor_credit_id == row.id))
    for b in r.get("bills_credited") or r.get("bills") or []:
        s.add(
            CreditBill(
                vendor_credit_id=row.id,
                bill_id=link(ctx, "bills", b.get("bill_id")),
                zoho_credit_bill_id=text(b.get("vendor_credit_bill_id"), 40),
                amount_applied=money(b, "amount", "amount_applied"),
                date=day(b.get("date")),
            )
        )


DOC_SPECS: dict[str, Spec] = {
    "purchase_orders": Spec("purchase_orders", "purchaseorders", "purchaseorders", "purchaseorder_id", PurchaseOrder,
                            po_fields, params={**NEWEST_FIRST}, detail_key="purchaseorder", children=po_children),
    # Zoho Books answers purchase receives only when Inventory is enabled (it is in this org); checked on first run.
    "purchase_receives": Spec("purchase_receives", "purchasereceives", "purchasereceives", "receive_id",
                              PurchaseReceive, receive_fields, params={**NEWEST_FIRST},
                              detail_key="purchasereceive", children=receive_children),
    "bills": Spec("bills", "bills", "bills", "bill_id", Bill, bill_fields,
                  params={**NEWEST_FIRST}, detail_key="bill", children=bill_children),
    "vendor_payments": Spec("vendor_payments", "vendorpayments", "vendorpayments", "payment_id", VendorPayment,
                            payment_fields, params={**NEWEST_FIRST}, detail_key="vendorpayment",
                            children=payment_children),
    "vendor_credits": Spec("vendor_credits", "vendorcredits", "vendor_credits", "vendor_credit_id", VendorCredit,
                           credit_fields, params={**NEWEST_FIRST}, detail_key="vendor_credit",
                           children=credit_children),
    "expenses": Spec("expenses", "expenses", "expenses", "expense_id", Expense, expense_fields,
                     params={**NEWEST_FIRST}, detail_key="expense", children=expense_children),
    "recurring_expenses": Spec("recurring_expenses", "recurringexpenses", "recurring_expenses",
                               "recurring_expense_id", RecurringExpense, rexp_fields,
                               detail_key="recurring_expense", children=rexp_children),
    "recurring_bills": Spec("recurring_bills", "recurringbills", "recurring_bills", "recurring_bill_id",
                            RecurringBill, rbill_fields, detail_key="recurring_bill", children=rbill_children),
}  # fmt: skip
# POs before bills (bill -> PO links), bills before payments and credits (allocations -> bills).
DOCUMENT_ORDER = (
    "purchase_orders",
    "purchase_receives",
    "bills",
    "vendor_payments",
    "vendor_credits",
    "expenses",
    "recurring_expenses",
    "recurring_bills",
)
