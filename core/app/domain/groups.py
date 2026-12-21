"""The client groups of Collection Approvals, defined once so every page and every sender uses the same rules:

- OVERDUE        Sales Team clients with fewer than 5 branches and an overdue amount
- CURRENT        the same clients with nothing overdue (only current invoices)
- OTHER          owner not in the Sales Team, and internal Rare accounts: never contacted
- MULTIBRANCH    5 or more branches (branch_counts: by parent when "Bill to parent" is ticked, else per contact): not
                 contacted unless AR explicitly approves (Approve and contact now)

Customer status (Active / Inactive in Zoho CRM) is NOT a group: an Inactive customer with an open balance is still
reminded. Port of dashboard/src/lib/approvals-data.ts and the tabs of routes/approvals.tsx.
"""

from typing import Any, Literal

from app.domain.common import num, s
from app.domain.invoice_selection import with_selection_restored
from app.domain.live_status import with_live_status

MIN_BRANCHES = 5
Group = Literal["OVERDUE", "CURRENT", "OTHER", "MULTIBRANCH"]


def company_key(client_id: Any) -> str:
    """Approvals are kept per company: the part of client_id before '___'."""
    return s(client_id).split("___")[0].strip().lower()


def parent_key(row: dict[str, Any]) -> str:
    return s(row.get("parent_name") or row.get("client_name")).strip().lower()


def is_retired(row: dict[str, Any]) -> bool:
    """n8n's `status` column: INACTIVE = retired (no open balance any more). Not the Zoho Customer Status."""
    return s(row.get("status")).upper() == "INACTIVE"


def _tri_state(value: Any) -> bool | None:
    if value is False or s(value) == "false":
        return False
    if value is True or s(value) == "true":
        return True
    return None


def _ids(value: Any) -> set[str]:
    items = value if isinstance(value, list) else s(value).split(",")
    return {s(x).strip() for x in items if s(x).strip()}


def branch_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    """How many branches decide 5+ for each client row (Prince, 21 Dec 2026). Branches with "Bill to parent" ticked
    count together under their parent, whatever contact they use; the others count only within their own client row
    (parent x contact). A row with billed branches counts all of its parent's billed branches plus its own others.
    Retired rows are skipped. Rows without bill_to_parent_ids (older data) count per row."""
    billed_by_parent: dict[str, set[str]] = {}
    for c in rows:
        if not is_retired(c):
            billed_by_parent.setdefault(parent_key(c), set()).update(_ids(c.get("bill_to_parent_ids")))
    out: dict[str, int] = {}
    for c in rows:
        if is_retired(c):
            continue
        own, billed = _ids(c.get("branch_customer_ids")), _ids(c.get("bill_to_parent_ids"))
        out[s(c.get("client_id"))] = (
            len(own | billed_by_parent.get(parent_key(c), set())) if billed else len(own)
        )
    return out


def prepare(row: dict[str, Any], today: str) -> dict[str, Any]:
    """Display view of a client row as the dashboard loads it: unticked invoices back in, status as of today."""
    return with_live_status(with_selection_restored(row), today)


def build_items(rows: list[dict[str, Any]], today: str) -> list[dict[str, Any]]:
    """Every client with an open balance, with the fields the groups depend on."""
    prepared = [prepare(r, today) for r in rows]
    counts = branch_counts(prepared)
    items = []
    for c in prepared:
        if is_retired(c) or not num(c.get("collection_amount")) > 0:
            continue
        count = counts.get(s(c.get("client_id")), 0)
        items.append(
            {
                "client_id": s(c.get("client_id")),
                "client_name": s(c.get("client_name")),
                "parent_name": s(c.get("parent_name")),
                "overdue": num(c.get("overdue_total")),
                "current": num(c.get("current_total")),
                "total": num(c.get("collection_amount")),
                "sales_team": _tri_state(c.get("sales_team")),
                "internal_account": c.get("internal_account") is True
                or s(c.get("internal_account")) == "true",
                "branch_count": count,
                "multibranch": count >= MIN_BRANCHES,
            }
        )
    return items


def group_of(item: dict[str, Any]) -> Group:
    if item["sales_team"] is False or item["internal_account"]:
        return "OTHER"  # internal Rare accounts are never contacted, whoever owns them
    if item["multibranch"]:
        return "MULTIBRANCH"
    return "OVERDUE" if item["overdue"] > 0 else "CURRENT"


def count_groups(items: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"OVERDUE": 0, "CURRENT": 0, "OTHER": 0, "MULTIBRANCH": 0}
    for item in items:
        counts[group_of(item)] += 1
    return counts
