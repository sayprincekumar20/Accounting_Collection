"""A branch with "Bill to parent" ticked belongs to its paying parent's client row (Prince, 21 Dec 2026). Pure.

Who pays comes from domain.payer (the tick only counts with a real parent, up the chain); the contact is the paying
account's own: Contact of = Accounting, else the Account Primary Contact (domain.payer_contact), never the branch's.
The reminder engine groups and sends the same way, so Collection Approvals shows one row per paying parent."""

from typing import Any

from app.domain.payer import Account, resolve_payer
from app.domain.payer_contact import pick_payer_contact


def billed_to_parent(
    account_id: str, accounts: dict[str, Account], contacts_by_account: dict[str, list[dict[str, Any]]]
) -> dict[str, Any] | None:
    """Directory-entry fields for a branch billed to its parent; None when the branch pays for itself (or the
    hierarchy cannot be resolved: it then keeps its own row and shows in Contacts to Fix as before)."""
    payer = resolve_payer(account_id, accounts)
    if payer.issue or not payer.payer_id or payer.payer_id == account_id:
        return None
    paying = accounts[payer.payer_id]
    picked = pick_payer_contact(contacts_by_account.get(paying.id, []))
    return {
        "parent_name": paying.name,
        "contact_person": picked.person if picked else "",
        "phone": picked.mobile if picked else "",
        "email": picked.email if picked else "",
        "contact_source": f"paying parent ({picked.source})" if picked else "paying parent (no contact)",
        "bill_to_parent": True,
    }
