"""Rows in the shape the dashboard already reads from the old tables (conversations, escalations, promise history).

Pure functions: the Messages page keeps working unchanged when it reads them from here instead of n8n.
"""

from typing import Any

from app.models import ClientMessage, Escalation, Promise


def _name(client_id: str, stored: str = "") -> str:
    return stored or client_id.split("___")[0]


def _iso(value: Any) -> str:
    return value.isoformat() if value is not None else ""


def conversation_row(m: ClientMessage) -> dict[str, Any]:
    return {
        "turn_id": str(m.id),
        "client_id": m.client_id,
        "client_name": _name(m.client_id),
        "channel": (m.channel or "").upper(),
        "direction": "INBOUND" if m.direction == "in" else "OUTBOUND",
        "message_text": m.body,
        "subject": m.subject,
        "timestamp": _iso(m.occurred_at),
        "thread_id": m.thread_id,
    }


WORKLIST_STATUS = {"open": "OPEN", "in_progress": "IN_PROGRESS", "resolved": "DONE"}


def escalation_row(e: Escalation) -> dict[str, Any]:
    return {
        "entry_id": e.ref,
        "ref": e.ref,
        "handled_by": e.assigned_to or "",
        "handled_at": _iso(e.resolved_at),
        "ar_note": e.ar_note or "",
        "client_id": e.client_id,
        "client_name": _name(e.client_id, e.client_name),
        "channel": (e.channel or "").upper(),
        "reason": e.reason,
        "summary": e.summary,
        "status": WORKLIST_STATUS.get(e.status, "OPEN"),
        "timestamp": _iso(e.created_at),
    }


def promise_row(p: Promise) -> dict[str, Any]:
    return {
        "entry_id": str(p.id),
        "client_id": p.client_id,
        "client_name": _name(p.client_id),
        "channel": (p.channel or "").upper(),
        "promise_date": p.promise_date.isoformat(),
        "reason": p.reason,
        "timestamp": _iso(p.created_at),
    }
