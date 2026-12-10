"""What the agents may do for one client right now, decided only by Accounting's approval (pure, no database).

Rule (Prince, 4 Dec): an invoice is in scope only when Accounting approved it on the Approve page for the current
weekly cycle. Every invoice starts ticked; unticked ones are out. Nothing is automated for a client without an
approval of this cycle. Within an approved invoice, Accounting's PDF / text / call choices apply (default: all three).
5+ branch accounts are PDF only unless Accounting unlocked them for the cycle. Internal accounts, employee-owned accounts and owners outside the Sales Team are never contacted.
"""

from datetime import datetime
from typing import Any

from app.domain.common import num, s
from app.domain.cycle import approval_counts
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
    if client.get("employee_account") is True:
        return "account owned by a Rare employee: never contacted"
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
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The invoices of the client that the agents may deal with, each with the channels Accounting allowed."""
    blocked = _blocked(client)
    approved_at = approval.get("approved_at") if approval else None
    approved = bool(approval and approval.get("approved") and approval_counts(approved_at, cycle_start))
    expired = bool(approval and approval.get("approved") and not approved)
    # 5+ branch accounts are PDF only unless Accounting unlocked them with this cycle's approval.
    multibranch = multibranch and not (approved and bool((approval or {}).get("allow_multibranch")))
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
    context = _reply_context(approved and not blocked, blocked, invoices, history or [], cycle_start)
    return {
        "client_id": s(client.get("client_id")),
        "company_key": company_key(client.get("client_id")),
        "approved": approved and not blocked,
        "automation_allowed": approved and not blocked,
        "reason": reason,
        "reply_context": context,
        "pdf_only": multibranch,
        "approved_by": s((approval or {}).get("approved_by")),
        "invoices": invoices,
        "not_in_scope": out_of_scope,
    }


def _reply_context(
    approved_now: bool,
    blocked: str,
    invoices: list[dict[str, Any]],
    history: list[dict[str, Any]],
    cycle_start: datetime,
) -> dict[str, Any]:
    """What an agent may base a REPLY on when the client writes first. Reminders, texts and calls need this week's
    approval; an answer to the client's own message may use the last approved week (flagged as earlier data)."""
    if approved_now:
        return {"source": "this_cycle", "stale": False, "invoices": invoices}
    if blocked:
        return {"source": "none", "reason": blocked, "invoices": []}
    newest = history[0] if history else None
    if newest and not newest["approved"] and approval_counts(newest["approved_at"], cycle_start):
        return {
            "source": "none",
            "reason": "Accounting removed the approval this cycle: hand to the AR team",
            "invoices": [],
        }
    for row in history:
        if not row["approved"]:
            continue
        skip = {s(x) for x in row.get("excluded_invoices") or []}
        return {
            "source": "earlier_cycle",
            "stale": True,
            "cycle_start": row["cycle_start"].isoformat(),
            "approved_by": s(row.get("approved_by")),
            "note": "Balances are as of that week: check the current balance in Zoho before stating an amount.",
            "invoices": [
                {
                    "invoice_number": s(i.get("invoice_number")),
                    "balance": num(i.get("balance")),
                    "status": s(i.get("status")),
                }
                for i in row.get("invoices") or []
                if s(i.get("invoice_number")) not in skip
            ],
        }
    return {
        "source": "none",
        "reason": "no approval history for this client: hand to the AR team",
        "invoices": [],
    }
