"""Builds the collection clients from the live Zoho copy. Port of n8n "Group By Parent Company" + "Add No-Contact Clients".

A branch is one Zoho customer with collectible invoices. Branches of the same parent company that share the same contact
are ONE client: client_id = PARENT NAME (upper case) + '___' + email, or + '___' + phone when there is no email. Email comes
first; a phone-only client is reached by SMS. Branches with no email and no phone are grouped as PARENT___NOCONTACT: shown
on the dashboard, never contacted. Internal Rare accounts are marked and never contacted.
"""

from typing import Any

from app.domain.invoice_rules import counter_date, rule_due_date

INTERNAL_NAMES = ("mssi", "mcssi", "sarisuki", "sari suki", "jan robert flores")
INTERNAL_EMAIL_DOMAINS = ("@rareglobalfood.com", "@meatandseafoods.com")


def normalize_phone(raw: Any) -> str | None:
    d = "".join(ch for ch in str(raw or "") if ch.isdigit())
    if len(d) >= 12:
        return d
    if len(d) == 11 and d.startswith("0"):
        return "63" + d[1:]
    if len(d) == 10:
        return "63" + d
    return d if len(d) >= 9 else None


def is_internal(parent_name: str, branch_name: str, email: str) -> bool:
    names = [str(n or "").lower().strip() for n in (parent_name, branch_name)]
    if any(x == s or s in x for x in names for s in INTERNAL_NAMES) or any(
        "rare global food" in x for x in names
    ):
        return True
    return str(email or "").lower().strip().endswith(INTERNAL_EMAIL_DOMAINS)


def invoice_detail(inv: dict[str, Any], today: str) -> dict[str, Any]:
    """One invoice as the dashboard shows it. Overdue = due date (counter date + the invoice's own terms) before today."""
    raw = inv.get("raw") or {}
    counter = counter_date(raw)
    due = rule_due_date(inv.get("invoice_date"), inv.get("due_date"), counter)
    return {
        "invoice_number": inv.get("invoice_number") or "",
        "balance": float(inv.get("balance") or 0),
        "amount": float(inv.get("total") or 0),
        "due_date": inv.get("due_date") or "",
        "invoice_date": inv.get("invoice_date") or "",
        "transaction_type": "Invoice",
        "status": "OVERDUE" if due and due < today else "CURRENT",
        "salesperson_name": inv.get("salesperson_name") or "",
        "po_number": str(raw.get("cf_customer_po_number") or "").strip(),
        "dr_number": str(raw.get("cf_receipt_number") or "").strip(),
        "counter_date": counter,
        "rule_due_date": due,
    }


def build_branch(entry: dict[str, Any], invoices: list[dict[str, Any]], today: str) -> dict[str, Any] | None:
    details = [invoice_detail(i, today) for i in invoices]
    if not details:
        return None
    parent = str(entry.get("parent_name") or entry["customer_name"]).strip()
    overdue = round(sum(d["balance"] for d in details if d["status"] == "OVERDUE"), 2)
    current = round(sum(d["balance"] for d in details if d["status"] != "OVERDUE"), 2)
    sales = next((d["salesperson_name"] for d in details if d["salesperson_name"]), "")
    return {
        "parent_id": parent.upper(), "parent_name": parent, "branch_name": entry["customer_name"],
        "customer_id": entry["customer_id"], "phone": entry.get("phone") or "", "email": (entry.get("email") or "").strip(),
        "contact_person": entry.get("contact_person") or "", "collection_amount": round(overdue + current, 2),
        "overdue_total": overdue, "current_total": current, "details": details,
        "invoice_numbers": ", ".join(d["invoice_number"] for d in details if d["invoice_number"]),
        "due_date": min((d["due_date"] for d in details if d["due_date"]), default=None),
        "credit_terms": entry.get("credit_terms") or "", "credit_limit": entry.get("credit_limit"),
        "segment": entry.get("segment") or "", "bill_to_parent": entry.get("bill_to_parent") is True, "collection_schedule": entry.get("collection_schedule") or "", "ar_owner": entry.get("ar_owner") or "", "sales_person": sales,
    }  # fmt: skip


def group_clients(branches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for b in branches:
        internal = is_internal(b["parent_name"], b["branch_name"], b["email"])
        phone = normalize_phone(b["phone"])
        if b["email"]:
            gid, channel = f"{b['parent_id']}___{b['email']}", "EMAIL"
        elif phone:
            gid, channel = f"{b['parent_id']}___{phone}", "SMS"
        else:
            gid, channel = f"{b['parent_id']}___NOCONTACT", "NONE"
        g = groups.get(gid)
        if g is None:
            g = groups[gid] = {
                "client_id": gid, "client_name": b["parent_name"], "preferred_channel": channel,
                "email": b["email"] if channel == "EMAIL" else "", "phone": phone or "" if channel != "NONE" else "",
                "contact_person": "" if channel == "NONE" else b["contact_person"], "collection_amount": 0.0,
                "overdue_total": 0.0, "current_total": 0.0, "due_date": None, "branches": [], "branch_customer_ids": [],
                "bill_to_parent_ids": [],
                "credit_terms": "", "credit_limit": None, "segment": "", "ar_owner": "", "collection_schedule": "", "sales_persons": [],
                "internal_account": False,
            }  # fmt: skip
        g["internal_account"] = g["internal_account"] or internal
        g["collection_schedule"] = g["collection_schedule"] or b.get("collection_schedule", "")
        g["ar_owner"] = (
            g["ar_owner"] or b["ar_owner"]
        )  # also for no-contact clients: the owner decides Other accounts
        if channel != "NONE":
            g["email"] = g["email"] or b["email"]
            g["phone"] = g["phone"] or phone or ""
            g["contact_person"] = g["contact_person"] or b["contact_person"]
            g["credit_terms"] = g["credit_terms"] or b["credit_terms"]
            if g["credit_limit"] is None and b["credit_limit"] is not None:
                g["credit_limit"] = b["credit_limit"]
            g["segment"] = g["segment"] or b["segment"]
        if b["due_date"] and (not g["due_date"] or b["due_date"] < g["due_date"]):
            g["due_date"] = b["due_date"]
        if b["sales_person"] and b["sales_person"] not in g["sales_persons"]:
            g["sales_persons"].append(b["sales_person"])
        for k in ("collection_amount", "overdue_total", "current_total"):
            g[k] = round(g[k] + b[k], 2)
        g["branch_customer_ids"].append(b["customer_id"])
        if b.get("bill_to_parent"):
            g["bill_to_parent_ids"].append(b["customer_id"])
        g["branches"].append({k: b[k] for k in ("branch_name", "collection_amount", "overdue_total", "current_total",
                                                "invoice_numbers", "details", "sales_person")})  # fmt: skip
    out = []
    for g in groups.values():
        if g["collection_amount"] > 0:
            g["viber_available"] = bool(g["phone"])
            g["gmail_available"] = bool(g["email"])
            g["sales_person"] = ", ".join(g.pop("sales_persons"))
            g["branch_count"] = len(g["branches"])
            out.append(g)
    return out
