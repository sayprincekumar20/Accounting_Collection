"""Sales Platform orders in the Finance Hub's own shape, and the rules for AR decisions. Pure: unit-tested in
tests/test_sales_orders.py.

Orders arrive by webhook in the shape agreed with the Sales team (hold, ar, release, recheck as nested objects, lines
as a list). Field names are read through `pick` with a few spellings each, so a small naming difference on their side
shows up as an empty cell rather than an error. If they rename a field, only this file changes.
"""

import hashlib
import hmac
from typing import Any

# What the AR team can decide on a held order. Release and keep on hold need a reason (3 to 300 characters).
ACTIONS = ("release", "keep_on_hold", "recheck_balance")
NEEDS_REASON = ("release", "keep_on_hold")
# A decision is "open" until the Sales Platform says it applied or refused it, or we gave up delivering it.
OPEN_STATES = ("sending", "sent")
# Retry gaps after a failed delivery, then hourly until 24 hours after the decision.
RETRY_MINUTES = (1, 5, 30)
GIVE_UP_HOURS = 24
MAX_SKEW_SECONDS = 300


def pick(raw: dict[str, Any] | None, *names: str, default: Any = None) -> Any:
    if not isinstance(raw, dict):
        return default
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


def maybe_money(v: Any) -> float | None:
    return None if v in (None, "") else money(v)


def text(v: Any) -> str:
    return "" if v is None else str(v).strip()


def address(v: Any) -> str:
    """An address as one line, whether it comes as a string or as Zoho's address object."""
    if isinstance(v, dict):
        parts = [v.get(k) for k in ("address", "street2", "city", "state", "zip", "country")]
        return ", ".join(text(p) for p in parts if text(p))
    return text(v)


def map_line(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "line_id": text(pick(raw, "line_id", "lineId", "id")),
        "item_id": text(pick(raw, "item_id", "itemId")),
        "sku": text(pick(raw, "sku")),
        "item_name": text(pick(raw, "item_name", "itemName", "name")),
        "category": text(pick(raw, "category")),
        "brand": text(pick(raw, "brand")),
        "quantity": money(pick(raw, "quantity", "qty")),
        "uom": text(pick(raw, "uom", "unit")),
        "order_in_box": bool(pick(raw, "order_in_box", "orderInBox", default=False)),
        "boxes": maybe_money(pick(raw, "boxes")),
        "kg_per_box": maybe_money(pick(raw, "kg_per_box", "kgPerBox")),
        "rate": money(pick(raw, "rate", "unitPrice")),
        "rate_ex_vat": money(pick(raw, "rate_ex_vat", "rateExVat")),
        "tax_name": text(pick(raw, "tax_name", "taxName")),
        "tax_percentage": maybe_money(pick(raw, "tax_percentage", "taxPercentage")),
        "tax_amount": money(pick(raw, "tax_amount", "taxAmount")),
        "line_total": money(pick(raw, "line_total", "lineTotal", "item_total", "amount")),
        "est_cost": money(pick(raw, "cost_basis", "costBasis", "est_cost")),
        "margin_pct": money(pick(raw, "margin_pct", "marginPct")),
        "qty_packed": money(pick(raw, "zoho_qty_packed", "zohoQtyPacked")),
        "qty_shipped": money(pick(raw, "zoho_qty_shipped", "zohoQtyShipped")),
        "qty_invoiced": money(pick(raw, "zoho_qty_invoiced", "zohoQtyInvoiced")),
        "qty_cancelled": money(pick(raw, "zoho_qty_cancelled", "zohoQtyCancelled")),
    }


def map_order(raw: dict[str, Any]) -> dict[str, Any]:
    """The order the Sales Platform sent, shaped for the Finance Hub page."""
    hold = pick(raw, "hold", default={})
    ar = pick(raw, "ar", "arSnapshot", default={})
    release = pick(raw, "release", default={})
    recheck = pick(raw, "recheck", default={})
    lines = pick(raw, "lines", "line_items", default=[])
    return {
        "id": text(pick(raw, "id", "ROWID")),
        "so_number": text(pick(raw, "so_ref", "soRef", "so_number")),
        "zoho_so_number": text(pick(raw, "zoho_salesorder_number", "zohoSalesorderNumber")),
        "status": text(pick(raw, "status", default="unknown")).lower() or "unknown",
        "previous_status": text(pick(raw, "previous_status", "previousStatus")).lower(),
        "customer_id": text(pick(raw, "customer_id", "customerId")),
        "customer_name": text(pick(raw, "customer_name", "customerName")),
        "salesperson": text(pick(raw, "salesperson", "salesperson_name", "salespersonName")),
        "channel": text(pick(raw, "channel")),
        "branch": text(pick(raw, "branch", "branch_name", "branchName")),
        "warehouse": text(pick(raw, "warehouse", "warehouse_name", "warehouseName")),
        "created_by": text(pick(raw, "created_by_name", "createdByName", "created_by")),
        "created_at": text(pick(raw, "created_at", "createdAt")),
        "order_date": text(pick(raw, "order_date", "orderDate")),
        "delivery_date": text(pick(raw, "delivery_date", "deliveryDate")),
        "customer_po": text(pick(raw, "customer_po_number", "customerPoNumber")),
        "fulfillment_type": text(pick(raw, "fulfillment_type", "fulfillmentType")),
        "payment_requirements": text(pick(raw, "requirements_for_payment", "requirementsForPayment")),
        "transport_mode": text(pick(raw, "mode_of_transportation", "modeOfTransportation")),
        "notes": text(pick(raw, "notes")),
        "shipping_address": address(pick(raw, "shipping_address", "shippingAddress")),
        "billing_address": address(pick(raw, "billing_address", "billingAddress")),
        "sub_total": money(pick(raw, "sub_total", "subTotal")),
        "tax_total": money(pick(raw, "tax_total", "taxTotal")),
        "shipping": money(pick(raw, "shipping_charge", "shippingCharge")),
        "total": money(pick(raw, "total")),
        "tax_inclusive": bool(pick(raw, "is_inclusive_tax", "isInclusiveTax", default=False)),
        "payment_terms": text(pick(raw, "payment_terms_label", "paymentTermsLabel", "payment_terms")),
        "zoho_invoice_status": text(pick(raw, "zoho_invoice_status", "zohoInvoiceStatus")),
        "hold": {
            "reason": text(pick(hold, "reason")),
            "held_at": text(pick(hold, "held_at", "heldAt")),
            "held_by": text(pick(hold, "held_by_name", "heldByName", "held_by")),
            "trigger": text(pick(hold, "trigger")),
            "threshold": maybe_money(pick(hold, "limit", "threshold")),
            "overdue_at_hold": maybe_money(pick(hold, "overdue_at_hold", "overdueAtHold")),
        },
        "customer_ar": {
            "overdue_balance": maybe_money(pick(ar, "overdue_balance", "overdueBalance")),
            "total_receivable": maybe_money(pick(ar, "total_receivable", "totalReceivable")),
            "as_of": text(pick(ar, "as_of", "asOf")),
        },
        "release": {
            "reason": text(pick(release, "reason")),
            "released_by": text(pick(release, "released_by_name", "releasedByName")),
            "released_at": text(pick(release, "released_at", "releasedAt")),
            "source": text(pick(release, "source")),
        },
        "recheck": {
            "status": text(pick(recheck, "status")),
            "checked_at": text(pick(recheck, "checked_at", "checkedAt")),
        },
        "lines": [map_line(x) for x in lines if isinstance(x, dict)] if isinstance(lines, list) else [],
    }


def signature(secret: str, timestamp: str, body: bytes) -> str:
    """'sha256=' + hex HMAC-SHA256 of 'timestamp.' + raw body, the agreed signature in both directions."""
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def signature_ok(
    secret: str, timestamp: str | None, given: str | None, body: bytes, now_epoch: float
) -> bool:
    """True only when a secret is set, the timestamp is within 5 minutes and the signature matches exactly."""
    if not secret or not timestamp or not given:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs(now_epoch - ts) > MAX_SKEW_SECONDS:
        return False
    return hmac.compare_digest(given.strip().encode(), signature(secret, str(ts), body).encode())


def reason_problem(action: str, reason: str) -> str | None:
    """Why this decision cannot be sent as written, or None."""
    if action not in ACTIONS:
        return "unknown action"
    if action in NEEDS_REASON and not 3 <= len(reason.strip()) <= 300:
        return "a reason (3 to 300 characters) is required"
    if len(reason) > 300:
        return "the reason is longer than 300 characters"
    return None


def retry_after_minutes(attempts: int) -> int:
    """Minutes to wait before the next delivery try, after `attempts` failed tries (1, 5, 30, then hourly)."""
    return RETRY_MINUTES[attempts - 1] if 1 <= attempts <= len(RETRY_MINUTES) else 60


def final_refusal(status: int) -> bool:
    """A refusal the Sales Platform will give again however often we try (bad input, not allowed now). Auth errors,
    404 (not deployed yet), 408, 429 and 5xx are worth retrying."""
    return status in (400, 409, 410, 422)
