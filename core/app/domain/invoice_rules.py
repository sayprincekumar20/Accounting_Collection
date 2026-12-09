"""Business rules applied AFTER invoices are fetched (the stored invoices are never filtered, so a rule can change
later without fetching again). Same rules as the n8n fetch workflow, so the two can be compared one to one.

Collectible = a real open balance:
- not voided or deleted, balance above zero, invoice total above zero
- ROUND-OFF RULE (n8n "Ignore Round-Off Invoices (1.1%)"): the balance as a percentage of the invoice total, rounded
  to 1 decimal, is above MIN_BALANCE_PCT. 1.13% rounds to 1.1% and is ignored, 1.16% rounds to 1.2% and is kept.
  This is what is left after a customer withholds tax (about 1%): it is not chased.

Due date (n8n "Classify By Invoice Payment Terms"): the base date is the Date Counter (Zoho invoice custom field
cf_date_counter) when the invoice has one, else the invoice date; the due date is the base date plus the invoice's own
payment terms in days (Zoho due date minus Zoho invoice date). Without a Date Counter this equals Zoho's due date.
"""

import math
from datetime import date, timedelta
from typing import Any

DEFAULT_MIN_BALANCE_PCT = 1.1
DATE_COUNTER_FIELD_ID = "4489499000108697487"


def is_collectible(
    balance: Any, total: Any, status: Any, deleted: bool = False, min_pct: float = DEFAULT_MIN_BALANCE_PCT
) -> bool:
    if deleted or str(status or "").lower() in ("void", "closed", "paid", "draft"):
        return False
    bal = float(balance or 0)
    tot = float(total or 0)
    if bal <= 0 or tot <= 0:
        return False
    pct = (
        math.floor(bal / tot * 1000 + 0.5) / 10
    )  # percentage rounded to 1 decimal, halves up (like JavaScript)
    return pct > min_pct


def counter_date(raw: Any) -> str:
    """The invoice's Date Counter as YYYY-MM-DD, or '' when it has none."""
    if not isinstance(raw, dict):
        return ""
    for f in raw.get("custom_fields") or []:
        if isinstance(f, dict) and str(f.get("customfield_id")) == DATE_COUNTER_FIELD_ID and f.get("value"):
            return str(f["value"])[:10]
    return str(raw.get("cf_date_counter") or "")[:10]


def rule_due_date(invoice_date: Any, zoho_due: Any, counter: Any = "") -> str:
    """Counter date (else invoice date) plus the invoice's own payment terms in days; Zoho's due date as the fallback."""
    try:
        inv = date.fromisoformat(str(invoice_date)[:10])
        due = date.fromisoformat(str(zoho_due)[:10])
        base = date.fromisoformat(str(counter)[:10]) if counter else inv
    except ValueError:
        return str(zoho_due or "")[:10]
    days = (due - inv).days
    return (base + timedelta(days=days)).isoformat() if days >= 0 else str(zoho_due)[:10]
