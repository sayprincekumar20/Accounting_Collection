"""Business rules applied AFTER invoices are fetched (the stored invoices are never filtered, so a rule can change
later without fetching again).

Collectible = a real open balance:
- not voided or deleted, balance above zero
- balance of at least MIN_BALANCE_PCT of the invoice total (default 1.1): what is left after a customer withholds
  tax (about 1%) is not chased.
"""

from typing import Any

DEFAULT_MIN_BALANCE_PCT = 1.1


def is_collectible(
    balance: Any, total: Any, status: Any, deleted: bool = False, min_pct: float = DEFAULT_MIN_BALANCE_PCT
) -> bool:
    if deleted or str(status or "").lower() in ("void", "closed", "paid", "draft"):
        return False
    bal = float(balance or 0)
    if bal <= 0:
        return False
    tot = float(total or 0)
    return tot <= 0 or bal >= tot * min_pct / 100
