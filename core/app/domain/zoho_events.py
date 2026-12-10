"""Turning whatever Zoho posts into one plain event. Zoho's webhook body depends on how the rule was set up, so this
accepts the shapes Zoho actually produces: a JSON object (with the record under `invoice` / `account` / ...), the same
JSON wrapped as a string in `JSONString` or `payload`, or the record fields at the top level."""

import json
from typing import Any

from app.domain.common import s

KINDS = {
    "invoice": "inventory",
    "creditnote": "inventory",
    "payment": "inventory",
    "customerpayment": "inventory",
}


def _unwrap(body: dict[str, Any]) -> dict[str, Any]:
    raw = body.get("JSONString") or body.get("jsonstring") or body.get("payload")
    if isinstance(raw, str):
        try:
            inner = json.loads(raw)
            if isinstance(inner, dict):
                return inner
        except ValueError:
            pass
    return body


def parse_event(body: dict[str, Any]) -> dict[str, Any]:
    """-> {source, kind, action, record_id, record}. kind 'unknown' when nothing recognisable is in the body."""
    data = _unwrap(body)
    action = s(data.get("action") or data.get("event") or body.get("action")).lower()
    action = "delete" if "delet" in action else "upsert"
    for key, kind in (
        ("invoice", "invoice"),
        ("creditnote", "creditnote"),
        ("customerpayment", "payment"),
        ("payment", "payment"),
    ):
        rec = data.get(key)
        if isinstance(rec, dict):
            ident = s(rec.get(f"{key}_id") or rec.get("invoice_id") or rec.get("payment_id") or rec.get("id"))
            return {
                "source": "inventory",
                "kind": kind,
                "action": action,
                "record_id": ident or None,
                "record": rec,
            }
    for key in ("account", "Accounts"):
        rec = data.get(key)
        if isinstance(rec, dict):
            return {
                "source": "crm",
                "kind": "account",
                "action": action,
                "record_id": s(rec.get("id")) or None,
                "record": rec,
            }
    if data.get("invoice_id") or data.get("invoice_number"):
        return {
            "source": "inventory",
            "kind": "invoice",
            "action": action,
            "record_id": s(data.get("invoice_id")) or None,
            "record": data,
        }
    if data.get("Account_Name") and data.get("id"):
        return {
            "source": "crm",
            "kind": "account",
            "action": action,
            "record_id": s(data.get("id")),
            "record": data,
        }
    return {"source": "unknown", "kind": "unknown", "action": "upsert", "record_id": None, "record": {}}


def invoice_fields(rec: dict[str, Any]) -> dict[str, Any]:
    def money(v: Any) -> float | None:
        try:
            return None if v in (None, "") else round(float(v), 2)
        except (TypeError, ValueError):
            return None

    return {
        "invoice_number": s(rec.get("invoice_number")) or None,
        "customer_id": s(rec.get("customer_id")) or None,
        "customer_name": s(rec.get("customer_name")) or None,
        "status": s(rec.get("status")).lower() or None,
        "invoice_date": s(rec.get("date"))[:10] or None,
        "due_date": s(rec.get("due_date"))[:10] or None,
        "total": money(rec.get("total")),
        "balance": money(rec.get("balance")),
        "currency_code": s(rec.get("currency_code")) or None,
        "salesperson_name": s(rec.get("salesperson_name")) or None,
        "last_modified": s(rec.get("last_modified_time")) or None,
    }
