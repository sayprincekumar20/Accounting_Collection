"""Who is in the Sales Team, and which clients are therefore never contacted. Pure; unit-tested."""

from typing import Any


def name_key(name: Any) -> str:
    return " ".join(str(name or "").lower().split())


def is_employee_owner(owner: Any, employee_owners: str) -> bool:
    """True when the Zoho account owner is on the comma separated employee list (case and spacing ignored)."""
    key = name_key(owner)
    return bool(key) and key in {name_key(x) for x in str(employee_owners or "").split(",") if x.strip()}


def members_of(
    group: str, users: list[dict[str, Any]], groups_of: dict[str, list[str]]
) -> list[dict[str, str]]:
    """The users who belong to the group (compared without case or extra spaces)."""
    want = name_key(group)
    out = []
    for u in users:
        uid = str(u.get("id") or "")
        if any(name_key(g) == want for g in groups_of.get(uid, [])):
            out.append({"user_id": uid, "full_name": str(u.get("full_name") or u.get("name") or "")})
    return [m for m in out if m["full_name"]]


def apply_sales_team(clients: list[dict[str, Any]], members: set[str], employee_owners: str = "") -> None:
    """Sets client['sales_team']: True when the Account Owner is a member, False when not, None when the team is not
    known yet (no members loaded) or the client has no owner. Unknown never excludes anybody."""
    for c in clients:
        owner = name_key(c.get("ar_owner"))
        c["sales_team"] = None if not members or not owner else owner in members
        # Jackson Lim's accounts are internal too (Prince, 7 Dec): same section and same rules as employee-owned ones.
        c["employee_account"] = is_employee_owner(c.get("ar_owner"), employee_owners) or (
            "jackson lim" in name_key(c.get("sales_person"))
        )
