"""Fields Zoho Books shows on its Purchases screens that have no column of their own, taken from the stored Zoho record
(`raw`, already scrubbed of bank numbers). No Zoho calls and no database change: only display.

Zoho names a few of these differently on different records, so each looks at the known names in turn.
"""

import datetime as dt
from typing import Any

MANILA = dt.timezone(dt.timedelta(hours=8))


def first(raw: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        v = raw.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def overdue_days(
    due: dt.date | None, balance: Any, status: str | None, today: dt.date | None = None
) -> int | None:
    """Days a bill is past its due date while something is still owed (Zoho: "OVERDUE BY 6 DAYS")."""
    if not due or status in ("paid", "void", "draft", "pending_approval"):
        return None
    try:
        if float(balance or 0) <= 0:
            return None
    except (TypeError, ValueError):
        return None
    today = today or dt.datetime.now(MANILA).date()
    days = (today - due).days
    return days if days > 0 else None


def list_extras(module: str, row: Any) -> dict[str, Any]:
    raw = row.raw or {}
    out: dict[str, Any] = {
        "branch_name": first(raw, "branch_name", "location_name"),
        "currency_symbol": first(raw, "currency_symbol"),
    }
    if module == "vendors":
        out = {"vendor_number": first(raw, "contact_number", "vendor_number")}
    elif module == "bills":
        out["transaction_posting_date"] = first(raw, "transaction_posting_date", "posting_date", "date")
        out["overdue_days"] = overdue_days(row.due_date, row.balance, row.status)
    elif module == "purchase_orders":
        out["received"] = row.received_status in ("received",) or first(raw, "received_status") == "received"
        out["billed"] = row.billed_status in ("billed",)
    elif module == "purchase_receives":
        out["billed"] = (row.billed_status or "").lower() == "billed" or bool(first(raw, "bill_id", "bills"))
    elif module == "vendor_payments":
        bills = ", ".join(str(b.get("bill_number")) for b in raw.get("bills") or [] if b.get("bill_number"))
        out["bill_numbers"] = first(raw, "bill_numbers") or bills
        out["status"] = first(raw, "status", "payment_status") or "paid"
    elif module == "recurring_expenses":
        out["account_name"] = first(raw, "account_name")
    return out


def _addr(a: Any) -> list[str]:
    if not isinstance(a, dict):
        return []
    city = " ".join(str(a[k]) for k in ("city", "state", "zip") if a.get(k))
    lines = [a.get("attention"), a.get("address"), a.get("street2"), city, a.get("country")]
    return [str(x) for x in lines if x]


def detail_extras(module: str, row: Any) -> dict[str, Any]:
    """Approval, custom fields, addresses, Zoho Expense details, tags: as on Zoho's detail page."""
    raw = row.raw or {}
    out = list_extras(module, row)
    out["submitted_by"] = first(raw, "submitted_by_name", "submitter_name", "submitted_by")
    out["approved_by"] = first(raw, "approver_name", "approved_by_name", "approved_by") or ", ".join(
        str(a.get("approver_name"))
        for a in raw.get("approvers") or []
        if isinstance(a, dict) and a.get("status") == "approved" and a.get("approver_name")
    )
    out["payment_terms_label"] = first(raw, "payment_terms_label")
    out["custom_fields"] = [
        {"label": cf.get("label"), "value": cf.get("value_formatted") or cf.get("value")}
        for cf in raw.get("custom_fields") or []
        if isinstance(cf, dict) and cf.get("label") and cf.get("value") not in (None, "")
    ]
    out["tags"] = [
        {"name": t.get("tag_name"), "value": t.get("tag_option_name")}
        for t in raw.get("tags") or []
        if isinstance(t, dict) and t.get("tag_name")
    ]
    out["vendor_address"] = _addr(first(raw, "billing_address", "vendor_address"))
    out["delivery_address"] = _addr(first(raw, "delivery_address", "shipping_address"))
    out["order_number"] = first(raw, "reference_number", "purchaseorder_number")
    out["shipment_method"] = first(raw, "ship_via", "shipment_method")
    out["attachments"] = attachments(raw)
    out["history"] = history(raw)
    out["withholding"] = [
        {"name": t.get("tds_name"), "percentage": t.get("tds_percentage"), "amount": t.get("tds_amount")}
        for t in raw.get("tds_summary") or []
        if isinstance(t, dict) and t.get("tds_amount") not in (None, "", 0)
    ]
    out["discount_total"] = raw.get("discount_total") or None
    if module == "expenses":
        out["employee"] = first(raw, "employee_name", "user_name")
        out["report_name"] = first(raw, "report_name")
        out["report_number"] = first(raw, "report_number")
        out["merchant"] = first(raw, "merchant_name")
        out["is_billable"] = bool(raw.get("is_billable"))
    if module == "vendors":
        out["source"] = first(raw, "source_formatted", "source")
        out["business_style"] = first(raw, "cf_business_style")
        out["billing_address"] = _addr(raw.get("billing_address"))
        out["shipping_address"] = _addr(raw.get("shipping_address"))
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


def line_extras(parent_raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """SKU, warehouse and received/billed quantities of each line, by Zoho line id."""
    out: dict[str, dict[str, Any]] = {}
    for li in parent_raw.get("line_items") or []:
        if isinstance(li, dict) and li.get("line_item_id"):
            out[str(li["line_item_id"])] = {
                k: v
                for k, v in {
                    "sku": li.get("sku"),
                    "warehouse_name": li.get("warehouse_name") or li.get("location_name"),
                    "quantity_received": li.get("quantity_received"),
                    "quantity_billed": li.get("quantity_billed"),
                    "unit": li.get("unit"),
                }.items()
                if v not in (None, "")
            }
    return out


def attachments(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """The files attached in Zoho (name, type, size, when). The files themselves stay in Zoho."""
    out = []
    for d in raw.get("documents") or []:
        if isinstance(d, dict) and d.get("file_name"):
            out.append(
                {
                    "file_name": d.get("file_name"),
                    "file_type": d.get("file_type"),
                    "size": d.get("file_size_formatted"),
                    "uploaded_on": d.get("uploaded_on"),
                }
            )
    return out


def history(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """What Zoho's record tells about its life: created, submitted, each approval, last changed. Names only (no
    emails or photos). Oldest first."""
    events: list[dict[str, Any]] = []

    def add(when: Any, what: str, who: Any = None) -> None:
        if when:
            events.append({"at": str(when), "what": what, "by": who or None})

    add(raw.get("created_time"), "Created", first(raw, "created_by_name"))
    add(raw.get("submitted_date"), "Submitted for approval", first(raw, "submitted_by_name", "submitted_by"))
    for level in raw.get("approval_path") or []:
        if not isinstance(level, dict):
            continue
        status = str(level.get("status") or "")
        if status in ("approved", "rejected"):
            add(
                level.get("approved_date"),
                "Approved" if status == "approved" else "Rejected",
                level.get("name"),
            )
    add(raw.get("last_modified_time"), "Last changed in Zoho", first(raw, "last_modified_by_name"))
    return sorted(
        events, key=lambda e: e["at"][:10]
    )  # by day; same day keeps Zoho's order (created, submitted, ...)
