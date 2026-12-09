"""Which contact of the paying account is used: Accounting, else the one marked Account Primary Contact. Pure.

Mobile and Email come from that contact only (no fallback to the phone field or to Inventory). A Philippine mobile is
normalised to 639xxxxxxxxx; anything else (a landline, a short number) is not a mobile."""

import re
from dataclasses import dataclass
from typing import Any

MOBILE = re.compile(r"^639\d{9}$")


@dataclass(frozen=True)
class Picked:
    person: str
    source: str  # Accounting | Primary
    mobile: str  # 639xxxxxxxxx or ""
    email: str
    status: str  # OK | NO_MOBILE | NO_CONTACT


def ph_mobile(raw: Any) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("0") and len(digits) == 11:
        digits = "63" + digits[1:]
    elif len(digits) == 10 and digits.startswith("9"):
        digits = "63" + digits
    return digits if MOBILE.match(digits) else ""


def _yes(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in ("true", "yes")


def _is_accounting(contact: dict[str, Any]) -> bool:
    of = contact.get("contact_of")
    return "Accounting" in of if isinstance(of, list) else (of or "") == "Accounting"


def _best(contacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    newest = sorted(contacts, key=lambda c: str(c.get("modified_time") or ""), reverse=True)
    marked_first = sorted(newest, key=lambda c: not _yes(c.get("is_primary")))
    return marked_first[0] if marked_first else None


def pick_payer_contact(contacts: list[dict[str, Any]]) -> Picked | None:
    chosen = _best([c for c in contacts if _is_accounting(c)])
    source = "Accounting"
    if chosen is None:
        chosen = _best([c for c in contacts if _yes(c.get("is_primary"))])
        source = "Primary"
    if chosen is None:
        return None
    mobile = ph_mobile(chosen.get("mobile"))
    email = str(chosen.get("email") or "").strip()
    status = "OK" if mobile else ("NO_MOBILE" if email else "NO_CONTACT")
    return Picked(str(chosen.get("full_name") or ""), source, mobile, email, status)
