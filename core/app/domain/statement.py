"""What the statement of account says, as pure data (the PDF is drawn from this).

Port of the rules of the n8n workflow "Generate Statement PDF" (node Build Statement Rows): every invoice of every
branch, oldest first; dates M/D/YYYY; amounts with thousands separators and two decimals; the status worked out AS
OF TODAY (an invoice already OVERDUE stays OVERDUE; otherwise OVERDUE once its due date is before today); totals
OVERDUE / CURRENT / TOTAL (a dash when zero). Unticked invoices (the Collection Approvals selection) are left out.
"""

import hashlib
import re
from datetime import datetime
from typing import Any

from app.domain.common import dumps, num, parse_json, s
from app.domain.invoice_selection import apply_selection, restore

ADDRESS = (
    "Address: Santana Grove, Unit SF02 Soreena Ave. cor. Dr. A Santos Ave., Brgy. San Antonio, Parañaque City"
)
VAT_LINE = "VAT Reg. TIN: 009-006-539-000"
HEADERS = ["Customer", "SI NO.", "Date", "Transaction Type", "Due Date", "Amount", "Balance", "Status"]
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def money(value: float) -> str:
    return f"{value:,.2f}"


def us_date(value: Any) -> str:
    """2026-10-08 -> 10/8/2026 (no leading zeros); anything unreadable is shown as it is."""
    text = s(value)
    try:
        d = datetime.strptime(text[:10], "%Y-%m-%d")
    except ValueError:
        return text
    return f"{d.month}/{d.day}/{d.year}"


def _sort_key(inv: dict[str, Any]) -> float:
    text = s(inv.get("invoice_date") or inv.get("due_date"))[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").timestamp()
    except ValueError:
        return 0.0


def _status_today(inv: dict[str, Any], today_iso: str) -> str:
    due = s(inv.get("due_date"))[:10]
    if s(inv.get("status")).upper() == "OVERDUE":
        return "OVERDUE"
    if _ISO_DAY.match(due) and due < today_iso:
        return "OVERDUE"
    return "CURRENT"


def selected_invoices(row: dict[str, Any], excluded: list[str] | None) -> list[dict[str, Any]]:
    """Every open invoice of one client (its branch name in `_branch`), without the unticked ones, oldest first."""
    full = restore(
        parse_json(row.get("branches_data"), []), parse_json(row.get("excluded_invoices_data"), [])
    )
    kept, _, _ = apply_selection(full, excluded or [])
    invoices = []
    for branch in kept:
        for inv in parse_json(branch.get("invoice_details"), []):
            invoices.append({**inv, "_branch": s(branch.get("branch_name"))})
    invoices.sort(key=_sort_key)
    return invoices


def invoice_status(inv: dict[str, Any], today_iso: str) -> str:
    return _status_today(inv, today_iso)


def statement_data(row: dict[str, Any], excluded: list[str] | None, today_iso: str) -> dict[str, Any]:
    """The statement of one client for `today_iso` (Manila, YYYY-MM-DD), without the unticked invoices."""
    invoices = selected_invoices(row, excluded)
    if not invoices:
        raise ValueError("no invoices to show on the statement")
    rows = []
    overdue = 0.0
    current = 0.0
    for inv in invoices:
        status = _status_today(inv, today_iso)
        rows.append(
            {
                "branch": inv["_branch"],
                "si": re.sub(r"^\s*SI\s*", "", s(inv.get("invoice_number")), flags=re.IGNORECASE).strip(),
                "date": us_date(inv.get("invoice_date") or inv.get("due_date")),
                "type": s(inv.get("transaction_type")) or "Invoice",
                "due": us_date(inv.get("due_date")),
                "amount": money(num(inv.get("amount"))),
                "balance": money(num(inv.get("balance"))),
                "status": status,
            }
        )
        if status == "OVERDUE":
            overdue += num(inv.get("balance"))
        else:
            current += num(inv.get("balance"))
    name = s(row.get("client_name")) or s(row.get("parent_name")) or "Valued Customer"
    year, month, day = today_iso.split("-")
    body = {
        "client_name": name,
        "as_of": f"{month}/{day}/{year}",
        "rows": rows,
        "overdue": money(overdue) if overdue > 0 else "-",
        "current": money(current) if current > 0 else "-",
        "total": money(overdue + current),
    }
    # What is printed decides whether a confirmed PDF is still valid (the as-of date alone does not).
    printed = {k: v for k, v in body.items() if k != "as_of"}
    return {**body, "content_hash": hashlib.sha256(dumps(printed).encode("utf-8")).hexdigest()}
