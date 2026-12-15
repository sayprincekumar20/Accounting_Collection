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


def address(v: Any) -> str:
    """An address as one line, whether the Sales API sends a string or Zoho's address object."""
    if isinstance(v, dict):
        parts = [v.get(k) for k in ("address", "street2", "city", "state", "zip", "country")]
        return ", ".join(text(p) for p in parts if text(p))
    return text(v)


def ar_value(ar: dict[str, Any] | None, *names: str) -> float | None:
    if not ar:
        return None
    v = pick(ar, *names)
    return None if v is None else money(v)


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
        "tax_name": text(pick(raw, "tax_name", "taxName")),
        "est_cost": money(pick(raw, "cost_basis", "costBasis", "est_cost")),
        "margin_pct": money(pick(raw, "margin_pct", "marginPct")),
        "qty_invoiced": money(pick(raw, "zoho_qty_invoiced", "zohoQtyInvoiced")),
        "qty_shipped": money(pick(raw, "zoho_qty_shipped", "zohoQtyShipped")),
        "qty_cancelled": money(pick(raw, "zoho_qty_cancelled", "zohoQtyCancelled")),
    }


def map_order(raw: dict[str, Any]) -> dict[str, Any]:
    """One order, list row or detail, shaped like the Sales Platform's own order page."""
    status = text(pick(raw, "status", default="unknown")).lower() or "unknown"
    lines = pick(raw, "lines", "line_items", "items", default=[])
    ar_raw = pick(raw, "arSnapshot", "ar_snapshot")
    ar = ar_raw if isinstance(ar_raw, dict) else None
    allowed = pick(raw, "allowedOrderActions", "allowed_actions")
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
        "created_at": text(pick(raw, "createdAt", "created_at", "CREATEDTIME", "submitted_at")),
        "created_by": text(pick(raw, "createdByName", "created_by_name", "created_by", "submitted_by")),
        "customer_po": text(
            pick(raw, "customer_po_number", "customerPoNumber", "customerPO", "reference_number")
        ),
        "fulfillment_type": text(pick(raw, "fulfillment_type", "fulfillmentType")),
        "payment_requirements": text(
            pick(raw, "requirements_for_payment", "paymentRequirements", "payment_requirements")
        ),
        "transport_mode": text(pick(raw, "mode_of_transportation", "modeOfTransportation", "transport_mode")),
        "notes": text(pick(raw, "notes")),
        "shipping_address": address(pick(raw, "shipping_address", "shippingAddress")),
        "billing_address": address(pick(raw, "billing_address", "billingAddress")),
        "hold": {
            "reason": text(pick(raw, "hold_reason", "holdReason")),
            "held_at": text(pick(raw, "held_at", "heldAt")),
            "held_by": text(pick(raw, "heldByName", "held_by_name", "held_by")),
            "trigger": text(pick(raw, "holdTrigger", "hold_trigger")),
            "recheck_status": text(pick(raw, "recheckStatus", "recheck_status")),
            "threshold": ar_value(ar, "threshold", "holdThreshold", "limit", "hold_limit")
            if pick(raw, "holdThreshold", "hold_threshold") is None
            else money(pick(raw, "holdThreshold", "hold_threshold")),
            "ar_snapshot": ar,
        },
        "customer_ar": {
            "overdue_balance": ar_value(ar, "overdue_balance", "overdueBalance", "overdue"),
            "total_receivable": ar_value(ar, "total_receivable", "totalReceivable", "receivable"),
            "as_of": text(pick(ar or {}, "as_of", "asOf", "checked_at", "checkedAt")),
        },
        "reject_reason": text(pick(raw, "reject_reason", "rejectReason")),
        "approved_at": text(pick(raw, "approvedAt", "approved_at")),
        "confirmed_at": text(pick(raw, "confirmedAt", "confirmed_at")),
        "updated_at": text(pick(raw, "MODIFIEDTIME", "modifiedtime", "modified_time", "modifiedTime")),
        # None = the Sales API did not say (list rows); a list = exactly what it allows now (order detail)
        "allowed_actions": [str(a) for a in allowed] if isinstance(allowed, list) else None,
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
