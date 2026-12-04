"""What the agents may do for one client right now, decided only by Accounting's approval (pure, no database).

Rule (Prince, 4 Dec): an invoice is in scope only when Accounting approved it on the Approve page for the current
weekly cycle. Every invoice starts ticked; unticked ones are out. Nothing is automated for a client without an
approval of this cycle. Within an approved invoice, Accounting's PDF / text / call choices apply (default: all three).
5+ branch accounts are PDF only. Internal accounts and owners outside the Sales Team are never contacted.
"""

from datetime import datetime
from typing import Any

from app.domain.common import num, s
from app.domain.groups import MIN_BRANCHES, company_key, parent_key

ALL = {"pdf": True, "text": True, "call": True}
NONE = {"pdf": False, "text": False, "call": False}


def multibranch_client_ids(clients: list[dict[str, Any]]) -> set[str]:
    """Clients whose parent company has 5 or more distinct branches (same count as the Approve page)."""
    by_parent: dict[str, set[str]] = {}
    for c in clients:
        ids = c.get("branch_customer_ids") or []
        ids = ids.split(",") if isinstance(ids, str) else ids
        by_parent.setdefault(parent_key(c), set()).update(s(i).strip() for i in ids if s(i).strip())
    return {s(c["client_id"]) for c in clients if len(by_parent.get(parent_key(c), ())) >= MIN_BRANCHES}


def _blocked(client: dict[str, Any]) -> str:
    if client.get("internal_account") is True:
        return "internal Rare account: never contacted"
    if client.get("sales_team") is False:
        return "owner not in the Sales Team: never contacted"
    if s(client.get("client_id")).endswith("___NOCONTACT"):
        return "no email and no phone: cannot be reached"
    return ""


def approved_scope(
    client: dict[str, Any],
    approval: dict[str, Any] | None,
    *,
    cycle_start: datetime,
    multibranch: bool,
) -> dict[str, Any]:
    """The invoices of the client that the agents may deal with, each with the channels Accounting allowed."""
    blocked = _blocked(client)
    approved_at = approval.get("approved_at") if approval else None
    approved = bool(approval and approval.get("approved") and approved_at and approved_at >= cycle_start)
    expired = bool(approval and approval.get("approved") and not approved)
    excluded = {s(x) for x in (approval or {}).get("excluded_invoices") or []}
    plan = (approval or {}).get("invoice_plan") or {}
    invoices: list[dict[str, Any]] = []
    out_of_scope: list[str] = []
    for branch in client.get("branches", []):
        for d in branch.get("details", []):
            number = s(d.get("invoice_number"))
            if not number or num(d.get("balance")) <= 0:
                continue
            if not approved or blocked or number in excluded:
                out_of_scope.append(number)
                continue
            ch = dict(ALL) | {k: bool(v) for k, v in (plan.get(number) or {}).items() if k in ALL}
            if multibranch:
                ch["text"] = ch["call"] = False
            invoices.append(
                {
                    "invoice_number": number,
                    "balance": num(d.get("balance")),
                    "due_date": s(d.get("rule_due_date") or d.get("due_date")),
                    "status": s(d.get("status")),
                    "channels": ch,
                }
            )
    if blocked:
        reason = blocked
    elif not approval or not approval.get("approved"):
        reason = "not approved by Accounting this cycle"
    elif expired:
        reason = "approval is from an earlier cycle: Accounting must approve again"
    else:
        reason = ""
    return {
        "client_id": s(client.get("client_id")),
        "company_key": company_key(client.get("client_id")),
        "approved": approved and not blocked,
        "reason": reason,
        "pdf_only": multibranch,
        "approved_by": s((approval or {}).get("approved_by")),
        "invoices": invoices,
        "not_in_scope": out_of_scope,
    }
