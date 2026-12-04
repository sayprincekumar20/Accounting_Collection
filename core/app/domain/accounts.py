"""Matching dashboard clients to Zoho CRM accounts, and the four filters (Channel, Sub Channel, Customer Status,
Account Level). The link is the company name, normalised; a client with no matching account is never hidden by a
filter that is not set, and is reported as `unmatched` so nobody mistakes a missing link for a missing customer."""

import re
from typing import Any

from app.domain.common import s

UNSET = "Unset"  # shown in the Customer Status filter for accounts where Zoho has no status
_NOISE = re.compile(r"\b(inc|corp|corporation|co|ltd|incorporated|the|company|phils?|philippines)\b")


def name_key(name: Any) -> str:
    text = s(name).lower().replace("&", "and")
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return " ".join(_NOISE.sub(" ", text).split())


def match_account(row: dict[str, Any], by_key: dict[str, list[dict[str, Any]]]) -> dict[str, Any] | None:
    """The account for a client row: own name first, then the parent's. Ambiguous (two accounts, same key) = no match."""
    for field in ("client_name", "parent_name"):
        found = by_key.get(name_key(row.get(field)))
        if found and len(found) == 1:
            return found[0]
    return None


def passes(account: dict[str, Any] | None, f: dict[str, Any]) -> bool:
    """f: optional channel / sub_channel / status / level, each a list of allowed values. Empty filter = everything."""
    if not any(f.get(k) for k in ("channel", "sub_channel", "status", "level")):
        return True
    if account is None:
        return False
    for key, field in (
        ("channel", "channel"),
        ("sub_channel", "sub_channel"),
        ("status", "customer_status"),
        ("level", "account_level"),
    ):
        allowed = f.get(key)
        value = s(account.get(field)) or (UNSET if field == "customer_status" else "")
        if allowed and value not in allowed:
            return False
    return True
