"""Compares what the Clients and Reminders pages would show from n8n's clients table with what they would show from
Zoho through the backend. READ-ONLY. Needs the n8n clients and approvals landed:
    python -m app.tools.import_n8n --tables clients,approvals
    python -m app.tools.page_parity
Per section: how many clients and how much money. Then the approvals: how many approved companies of n8n still exist
as a company in the backend's clients (a company that disappears would lose its approval).
Sales Team is not read from Zoho by the backend yet, so the 'owner not in Sales Team' section is n8n only.
"""

import json
import sys
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.contacts import build_clients
from app.config import get_settings
from app.db import get_engine
from app.domain.common import s
from app.domain.groups import build_items, company_key, group_of, is_retired
from app.domain.invoice_rules import is_collectible
from app.models import Invoice, N8nRow

SECTIONS = {"OVERDUE": "approve: overdue", "CURRENT": "approve: current only", "OTHER": "not contacted: owner not in Sales Team or internal", "MULTIBRANCH": "5+ branches: PDF only"}  # fmt: skip


def as_n8n_shape(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Backend clients use a list of branch ids; the n8n shape (which the group rules read) uses a comma string."""
    out = []
    for r in rows:
        ids = r.get("branch_customer_ids")
        out.append({**r, "branch_customer_ids": ",".join(ids) if isinstance(ids, list) else s(ids)})
    return out


def sections(rows: list[dict[str, Any]], today: str) -> dict[str, Any]:
    items = build_items(rows, today)
    out: dict[str, dict[str, float]] = {k: {"clients": 0, "total": 0.0, "overdue": 0.0} for k in SECTIONS}
    no_contact = [i for i in items if i["client_id"].endswith("___NOCONTACT")]
    for i in items:
        g = out[group_of(i)]
        g["clients"] += 1
        g["total"] += i["total"]
        g["overdue"] += i["overdue"]
    return {
        "clients": len(items),
        "internal": sum(1 for i in items if i["internal_account"]),
        "without_any_contact": {
            "clients": len(no_contact),
            "total": round(sum(i["total"] for i in no_contact), 2),
        },
        "sections": {
            SECTIONS[k]: {
                "clients": v["clients"],
                "total": round(v["total"], 2),
                "overdue": round(v["overdue"], 2),
            }
            for k, v in out.items()
        },  # fmt: skip
    }


def approvals_carry(approvals: list[dict[str, Any]], backend_rows: list[dict[str, Any]]) -> dict[str, Any]:
    companies = {company_key(r.get("client_id")) for r in backend_rows}
    approved = {company_key(a.get("client_id")): s(a.get("client_name")) for a in approvals if str(a.get("approved")).lower() == "true"}  # fmt: skip
    lost = sorted(name or key for key, name in approved.items() if key not in companies)
    return {"approved_companies_n8n": len(approved), "still_a_company_in_backend": len(approved) - len(lost), "no_longer_a_company": len(lost), "examples_no_longer_a_company": lost[:15]}  # fmt: skip


def why_lost(names: list[str], invoices: list[dict[str, Any]], min_pct: float) -> list[dict[str, Any]]:
    """For each approved company that is no longer a company: what the stored Zoho invoices say about it."""
    out = []
    for name in names:
        key = name.strip().lower()
        mine = [i for i in invoices if key and key in s(i.get("customer_name")).lower()]
        open_ = [i for i in mine if is_collectible(i["balance"], i["total"], i["status"], False, min_pct)]
        if not mine:
            why = "no invoice with this customer name in Zoho (test account, or the name is different there)"
        elif not open_:
            why = "has invoices but none collectible now (paid, or below the minimum balance)"
        else:
            why = "HAS collectible invoices but is not in the client list: investigate"
        words = " ".join(key.split()[:2])
        similar = sorted(
            {
                s(i.get("customer_name"))
                for i in invoices
                if words and words in s(i.get("customer_name")).lower()
            }
        )
        out.append({"company": name, "why": why, "invoices_found": len(mine), "collectible": len(open_), "similar_names_in_zoho": similar[:5]})  # fmt: skip
    return out


def biggest_differences(
    n8n: list[dict[str, Any]], backend: list[dict[str, Any]], top: int = 15
) -> list[dict[str, Any]]:
    """Per company (the part of client_id before '___'): the money on each side, largest gaps first."""

    def total(rows: list[dict[str, Any]]) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        for r in rows:
            v = out.setdefault(company_key(r.get("client_id")), [0.0, 0.0])
            v[0] += float(r.get("overdue_total") or 0)
            v[1] += float(r.get("current_total") or 0)
        return out

    a, b = total(n8n), total(backend)
    rows = []
    for k in set(a) | set(b):
        x, y = a.get(k, [0.0, 0.0]), b.get(k, [0.0, 0.0])
        if abs(sum(y) - sum(x)) > 0.01:
            rows.append({"company": k, "n8n_overdue": round(x[0], 2), "n8n_current": round(x[1], 2), "backend_overdue": round(y[0], 2), "backend_current": round(y[1], 2), "difference": round(sum(y) - sum(x), 2), "only_in": "backend" if k not in a else "n8n" if k not in b else "both"})  # fmt: skip
    return sorted(rows, key=lambda r: -abs(r["difference"]))[:top]


def owners_outside_team(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The Account Owners of the (not internal) clients that the Sales Team rule keeps out, biggest first, with each client."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.get("sales_team") is False and not r.get("internal_account"):
            v = out.setdefault(s(r.get("ar_owner")) or "(no owner)", {"clients": [], "total": 0.0})
            amount = float(r.get("collection_amount") or 0)
            v["total"] += amount
            v["clients"].append(
                {"client": s(r.get("client_id")).replace("___", " / "), "amount": round(amount, 2)}
            )
    result = []
    for owner, v in sorted(out.items(), key=lambda kv: -kv[1]["total"]):
        v["clients"].sort(key=lambda c: -c["amount"])
        result.append(
            {
                "owner": owner,
                "count": len(v["clients"]),
                "total": round(v["total"], 2),
                "clients": v["clients"],
            }
        )
    return result


def main() -> int:
    with Session(get_engine()) as session:
        n8n = [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == "clients"))]
        approvals = [r.data for r in session.scalars(select(N8nRow).where(N8nRow.table_name == "approvals"))]
        if not n8n:
            print(
                "No n8n clients landed: run  python -m app.tools.import_n8n --tables clients,approvals  first"
            )
            return 1
        today = datetime.now(ZoneInfo("Asia/Manila")).date().isoformat()
        backend = as_n8n_shape(build_clients(session, get_settings(), today))
        invoices = [
            {"customer_name": i.customer_name, "balance": i.balance, "total": i.total, "status": i.status}
            for i in session.scalars(select(Invoice).where(Invoice.deleted.is_(False)))
        ]
    carry = approvals_carry(approvals, backend)
    carry["why"] = why_lost(
        carry.pop("examples_no_longer_a_company"), invoices, get_settings().min_balance_pct
    )
    out = {
        "as_of": today,
        "n8n": sections([r for r in n8n if not is_retired(r)], today),
        "backend": sections(backend, today),
        "owners_outside_sales_team": owners_outside_team(backend),
        "approvals": carry,
        "biggest_differences_per_company": biggest_differences(
            [r for r in n8n if not is_retired(r)], backend
        ),
        "note": "Backend 'not contacted' = internal accounts + owner not in the CRM Sales Team group (sync_sales_team).",
    }
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
