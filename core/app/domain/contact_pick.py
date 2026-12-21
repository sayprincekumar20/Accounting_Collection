"""Which CRM contact is the one to contact for a customer, and its terms. Port of n8n "Classify & Enrich Customers".

Rule (n8n "Apply Parent Contact Rule"), in this order: 1) the branch account's Accounting contact (Contact of), 2) the
PARENT account's Accounting contact, 3) the branch account's Primary contact, 4) the PARENT account's Primary contact,
else no contact. Ties: both Accounting and Primary first, then the most recently modified. The contact linked to the
Inventory customer counts as a branch contact when it qualifies. Phone = mobile, else phone (digits only). Missing
phone or email fall back to the Inventory customer. Credit terms come from the CRM account, else the Inventory payment terms.
"""

import re
from typing import Any


def digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _yes(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in ("true", "yes")


def is_accounting(contact: dict[str, Any]) -> bool:
    of = contact.get("contact_of")
    return "Accounting" in of if isinstance(of, list) else (of or "") == "Accounting"


def _newest_first(contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(contacts, key=lambda c: str(c.get("modified_time") or ""), reverse=True)


def _accounting(contacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    found = sorted(
        [c for c in _newest_first(contacts) if is_accounting(c)], key=lambda c: not _yes(c.get("is_primary"))
    )
    return found[0] if found else None


def _primary(contacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    found = [c for c in _newest_first(contacts) if _yes(c.get("is_primary"))]
    return found[0] if found else None


def pick_contact(
    branch_contacts: list[dict[str, Any]],
    linked: dict[str, Any] | None,
    parent_contacts: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """(contact, where it came from), in n8n's order: branch Accounting, parent Accounting, branch Primary, parent Primary."""
    parent_contacts = parent_contacts or []
    if c := _accounting(branch_contacts):
        return c, "branch account (Accounting)"
    if c := _accounting(parent_contacts):
        return c, "parent account (Accounting)"
    c = _primary(branch_contacts) or (
        linked if linked and (is_accounting(linked) or _yes(linked.get("is_primary"))) else None
    )
    if c:
        return c, "branch account (Primary)"
    if c := _primary(parent_contacts):
        return c, "parent account (Primary)"
    return None, "none"


def credit_terms(account_terms: Any, inv_terms: Any, inv_label: Any) -> tuple[int | None, str]:
    """(days, label): the CRM account's Credit Terms when it has a number in it, else the Inventory payment terms."""
    m = re.search(r"\d+", str(account_terms or ""))
    if m:
        return int(m.group()), str(account_terms)
    if inv_terms not in (None, ""):
        days = int(inv_terms)
        return days, str(inv_label or f"{days} days")
    return None, ""


def directory_entry(
    customer_id: str,
    customer_name: str,
    inventory: dict[str, Any],
    account_contacts: list[dict[str, Any]],
    linked: dict[str, Any] | None,
    account: dict[str, Any] | None,
    parent_contacts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    best, source = pick_contact(account_contacts, linked, parent_contacts)
    phone = (digits(best.get("mobile")) or digits(best.get("phone"))) if best else ""
    email = (best.get("email") or "") if best else ""
    days, label = credit_terms(
        (account or {}).get("credit_terms"),
        inventory.get("payment_terms"),
        inventory.get("payment_terms_label"),
    )
    parent = (account or {}).get("parent_account") or (account or {}).get("name") or customer_name
    return {
        "customer_id": customer_id,
        "customer_name": customer_name,
        "parent_name": parent,
        "contact_person": (best.get("full_name") or "") if best else "",
        "contact_source": source,
        "phone": phone or inventory.get("mobile") or inventory.get("phone") or "",
        "email": email or inventory.get("email") or "",
        "credit_days": days,
        "credit_terms": label,
        "credit_limit": (account or {}).get("credit_limit"),
        "segment": (account or {}).get("industry") or "",
        "ar_owner": (account or {}).get("owner_name") or "",
        "collection_schedule": ", ".join(str(x) for x in ((account or {}).get("collection_schedule") or [])),
        "crm_linked": bool(best or linked or account),
        # "Bill to parent" ticked on the account, with a real parent (Zoho often fills Parent Account with itself).
        "bill_to_parent": bool(
            account
            and account.get("bill_to_parent") is True
            and account.get("parent_account_id")
            and account.get("parent_account_id") != account.get("zoho_id")
        ),
    }
