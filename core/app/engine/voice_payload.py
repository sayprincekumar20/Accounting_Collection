"""What Grace is told before she dials: the facts (and only these facts) she may speak, built from the frozen reminder snapshot.

Pure, no database, no network. It carries the same sixteen variables the n8n voice workflow sent, so the Vapi assistant's
prompt works unchanged. A fact that core does not have yet is sent as "not on file" so she never invents it."""

import re
from datetime import date, timedelta
from typing import Any

MAX_LINES = 15
GENERIC = "Hi, this is Grace from Rare Global Food's accounts team."
ROLES = {
    "accounting", "accounts", "account", "ar", "ap", "finance", "admin", "owner", "manager", "purchasing", "purchaser",
    "sales", "office", "staff", "team", "cashier", "billing", "boss", "sir", "maam", "madam", "mr", "ms", "mrs",
    "mister", "the", "unknown", "none", "n/a", "na", "customer", "client", "store", "shop",
}  # fmt: skip
COMPANY_WORDS = {
    "inc", "corp", "corporation", "co", "company", "trading", "foods", "food", "enterprises", "enterprise", "ltd",
    "llc", "resto", "restaurant", "bakery", "hotel", "market", "mart", "group", "holdings", "services", "kitchen",
}  # fmt: skip
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _words(person: str) -> list[str]:
    return re.sub(r"\s+", " ", (person or "").strip()).split(" ") if (person or "").strip() else []


def first_name(person: str) -> str:
    """The contact's first name in proper case, or '' when the field is a company, a role, a number or junk."""
    words = _words(person)
    if not words:
        return ""
    low = [w.lower().strip(".,") for w in words]
    if any(w in COMPANY_WORDS for w in low) or low[0] in ROLES or all(w in ROLES for w in low):
        return ""
    first = words[0]
    if len(first) < 2 or re.search(r"[\d@_/]", person) or not re.fullmatch(r"[A-Za-zÀ-ÿ'’.-]+", first):
        return ""
    return first[:1].upper() + first[1:].lower()


def greeting_for(person: str) -> str:
    name = first_name(person)
    return f"Hi {name}, this is Grace from Rare Global Food." if name else GENERIC


def vapi_number(raw: str) -> str:
    """A Philippine mobile number as +63 9xx xxx xxxx, or ValueError (a bad number is never dialled)."""
    d = re.sub(r"\D", "", raw or "")
    if d.startswith("09") and len(d) == 11:
        d = "63" + d[1:]
    elif d.startswith("9") and len(d) == 10:
        d = "63" + d
    if not re.fullmatch(r"639\d{9}", d):
        raise ValueError("not a Philippine mobile number")
    return "+" + d


def long_date(value: str | date) -> str:
    d = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    return f"{DAYS[d.weekday()]}, {d.strftime('%B')} {d.day}, {d.year}"


def short_date(value: str) -> str:
    d = date.fromisoformat(str(value)[:10])
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def money(x: float) -> str:
    return f"{float(x or 0):,.2f}"


def reference_table(today: date) -> str:
    monday = today - timedelta(days=today.weekday())
    lines = [f"today: {long_date(today)}", f"tomorrow: {long_date(today + timedelta(days=1))}"]
    for i, name in enumerate(DAYS):
        lines.append(f"this {name}: {long_date(monday + timedelta(days=i))}")
    for i, name in enumerate(DAYS):
        lines.append(f"next {name}: {long_date(monday + timedelta(days=7 + i))}")
    lines.append(f"next week (no day given): {long_date(monday + timedelta(days=11))}")
    return "\n".join(lines)


def _line(inv: dict[str, Any], show_branch: bool) -> str:
    parts = [f"Invoice {inv.get('number', '')}: balance PHP {money(inv.get('balance', 0))}"]
    if inv.get("overdue"):
        parts.append("OVERDUE")
    due = inv.get("rule_due_date") or inv.get("due_date")
    if due:
        parts.append(f"due {short_date(due)}")
    counter = inv.get("counter_date")
    parts.append(f"countered {short_date(counter)}" if counter else "not yet countered")
    text = " · ".join(parts)
    branch = str(inv.get("customer_name") or "").strip()
    return f"{text} [{branch}]" if show_branch and branch else text


def build_variable_values(
    snap: dict[str, Any],
    *,
    client_id: str,
    today: date,
    trigger_source: str = "WEEKLY_AUTO",
    requested_by: str = "",
) -> dict[str, Any]:
    invoices = list(snap.get("invoices") or [])
    show_branch = int(snap.get("branch_count") or 1) > 1
    lines = [_line(i, show_branch) for i in invoices[:MAX_LINES]]
    if len(invoices) > MAX_LINES:
        lines.append(f"... and {len(invoices) - MAX_LINES} more")
    dues = sorted(
        str(i.get("rule_due_date") or i.get("due_date"))
        for i in invoices
        if i.get("rule_due_date") or i.get("due_date")
    )
    terms = str(snap.get("credit_terms") or "") or next(
        (str(i["credit_terms"]) for i in invoices if i.get("credit_terms")), ""
    )
    limit = float(snap.get("credit_limit") or 0)
    person = str(snap.get("person") or "")
    return {
        "greeting": greeting_for(person),
        "client_id": client_id,
        "client_name": str(snap.get("payer") or ""),
        "contact_person": first_name(person),
        "collection_amount": money(snap.get("total") or 0),
        "invoice_count": len(invoices),
        "invoice_numbers": ", ".join(str(i.get("number", "")) for i in invoices),
        "invoice_list": "\n".join(lines),
        "due_date": short_date(dues[0]) if dues else "",
        "credit_terms": terms or "not on file",
        # The payer's credit limit from Zoho CRM (Prince, 15 Dec); "not on file" when Zoho has none.
        "credit_limit": f"PHP {money(limit)}" if limit > 0 else "not on file",
        "today_date": long_date(today),
        "today_plus10": long_date(today + timedelta(days=10)),
        "date_reference_table": reference_table(today),
        "trigger_source": trigger_source,
        "requested_by": requested_by,
    }  # fmt: skip
