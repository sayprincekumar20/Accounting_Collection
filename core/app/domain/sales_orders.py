"""Sales Module orders in the Finance Hub's own shape. Pure: unit-tested in tests/test_sales_orders.py.

The Sales API mixes snake_case (list rows, lines) and camelCase (order detail) and spells the change time three ways,
so every field is read through `pick`. If the Sales API renames a field, only this file changes.
"""

from typing import Any

HELD = "held"
# Statuses as the Sales Module uses them; anything else is shown as it comes.
STATUSES = ["draft", "for_approval", "confirmed", "delivered", "held", "void", "retired"]


def pick(raw: dict[str, Any], *names: str, default: Any = None) -> Any:
    for n in names:
        v = raw.get(n)
        if v not in (None, ""):
            return v
    return default


def money(v: Any) -> float:
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


def text(v: Any) -> str:
    return "" if v is None else str(v).strip()


def map_line(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "item_id": text(pick(raw, "item_id", "itemId")),
        "item_name": text(pick(raw, "item_name", "itemName", "name")),
        "sku": text(pick(raw, "sku")),
        "uom": text(pick(raw, "uom", "unit")),
        "quantity": money(pick(raw, "quantity", "qty")),
        "rate": money(pick(raw, "rate", "unitPrice")),
        "rate_ex_vat": money(pick(raw, "rate_ex_vat", "rateExVat")),
        "tax_id": text(pick(raw, "tax_id", "taxId")),
        "line_total": money(pick(raw, "line_total", "lineTotal", "item_total", "amount")),
        "qty_invoiced": money(pick(raw, "zoho_qty_invoiced", "zohoQtyInvoiced")),
        "qty_shipped": money(pick(raw, "zoho_qty_shipped", "zohoQtyShipped")),
        "qty_cancelled": money(pick(raw, "zoho_qty_cancelled", "zohoQtyCancelled")),
    }


def map_order(raw: dict[str, Any]) -> dict[str, Any]:
    """One order, list row or detail. Margin and cost fields are left out on purpose: accounting does not need them."""
    status = text(pick(raw, "status", default="unknown")).lower() or "unknown"
    lines = pick(raw, "lines", "line_items", "items", default=[])
    ar = pick(raw, "arSnapshot", "ar_snapshot")
    return {
        "id": text(pick(raw, "id", "ROWID", "rowid")),
        "so_number": text(pick(raw, "so_ref", "soRef", "so_number")),
        "zoho_so_number": text(pick(raw, "zoho_salesorder_number", "zohoSalesorderNumber")),
        "status": status,
        "customer_id": text(pick(raw, "customer_id", "customerId")),
        "customer_name": text(pick(raw, "customer_name", "customerName")),
        "salesperson": text(pick(raw, "salesperson_name", "salespersonName")),
        "channel": text(pick(raw, "channel")),
        "branch": text(pick(raw, "branch_name", "branchName")),
        "warehouse": text(pick(raw, "warehouse_name", "warehouseName")),
        "order_date": text(pick(raw, "order_date", "orderDate")),
        "delivery_date": text(pick(raw, "delivery_date", "deliveryDate")),
        "sub_total": money(pick(raw, "sub_total", "subTotal")),
        "tax_total": money(pick(raw, "tax_total", "total_tax_amount", "taxTotal", "totalTaxAmount")),
        "shipping": money(pick(raw, "shipping_charge", "shippingCharge")),
        "total": money(pick(raw, "total")),
        "payment_terms": text(pick(raw, "paymentTermsLabel", "payment_terms_label", "payment_terms")),
        "tax_inclusive": bool(pick(raw, "isInclusiveTax", "is_inclusive_tax", default=False)),
        "zoho_invoice_status": text(pick(raw, "zoho_invoice_status", "zohoInvoiceStatus")),
        "zoho_payment_status": text(pick(raw, "zoho_payment_status", "zohoPaymentStatus")),
        "zoho_shipment_status": text(pick(raw, "zoho_shipment_status", "zohoShipmentStatus")),
        "hold": {
            "reason": text(pick(raw, "hold_reason", "holdReason")),
            "held_at": text(pick(raw, "held_at", "heldAt")),
            "held_by": text(pick(raw, "heldByName", "held_by_name")),
            "trigger": text(pick(raw, "holdTrigger", "hold_trigger")),
            "recheck_status": text(pick(raw, "recheckStatus", "recheck_status")),
            "ar_snapshot": ar if isinstance(ar, dict) else None,
        },
        "reject_reason": text(pick(raw, "reject_reason", "rejectReason")),
        "approved_at": text(pick(raw, "approvedAt", "approved_at")),
        "confirmed_at": text(pick(raw, "confirmedAt", "confirmed_at")),
        "updated_at": text(pick(raw, "MODIFIEDTIME", "modifiedtime", "modified_time", "modifiedTime")),
        "allowed_actions": [
            str(a) for a in pick(raw, "allowedOrderActions", "allowed_actions", default=[]) or []
        ],
        "lines": [map_line(x) for x in lines if isinstance(x, dict)] if isinstance(lines, list) else [],
    }


def unwrap_list(body: Any) -> tuple[list[dict[str, Any]], int | None]:
    """The rows and, when the Sales API says it, the total count. Accepts a bare list or a list under a common key."""
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)], None
    if not isinstance(body, dict):
        return [], None
    for key in ("orders", "customers", "attachments", "items", "data", "rows", "results"):
        if isinstance(body.get(key), list):
            total = pick(body, "total", "count", "totalCount", "total_count")
            try:
                total_n = int(total) if total is not None else None
            except (TypeError, ValueError):
                total_n = None
            return [r for r in body[key] if isinstance(r, dict)], total_n
    return [], None


def unwrap_one(body: Any) -> dict[str, Any]:
    if isinstance(body, dict):
        for key in ("order", "data", "item"):
            if isinstance(body.get(key), dict):
                return body[key]
        return body
    return {}


def map_customer(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": text(pick(raw, "id", "customer_id", "contact_id", "ROWID")),
        "name": text(pick(raw, "name", "customer_name", "contact_name", "display_name")),
        "payment_terms": text(pick(raw, "paymentTermsLabel", "payment_terms_label", "payment_terms")),
    }
