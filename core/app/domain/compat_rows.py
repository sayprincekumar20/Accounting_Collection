"""Rows in the shape the dashboard already reads from the old tables (conversations, escalations, promise history).

Pure functions: the Messages page keeps working unchanged when it reads them from here instead of n8n.
"""

from typing import Any
from zoneinfo import ZoneInfo

from app.models import ClientMessage, EngineCycle, Escalation, Promise, ReminderAttempt, ReminderQueue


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


WORKLIST_STATUS = {
    "open": "OPEN",
    "in_progress": "IN_PROGRESS",
    "waiting_customer": "WAITING_FOR_CUSTOMER",
    "resolved": "DONE",
}


def escalation_row(e: Escalation) -> dict[str, Any]:
    return {
        "entry_id": e.ref,
        "ref": e.ref,
        "handled_by": e.assigned_to or "",
        "resolved_by": e.resolved_by or "",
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
        "status": p.status,
        "timestamp": _iso(p.created_at),
    }


# --- reminder log tables (old message_logs and daily_run_logs shapes) -------------------------------------------

TEXT_EVENTS = {
    "SENT": "SEND_SUCCESS",
    "FAILED": "SEND_FAILED",
    "RETRY": "SEND_RETRY",
    "UNKNOWN": "SEND_UNKNOWN",
}
NOT_QUEUED = {"SKIPPED", "WAITING_APPROVAL", "WAITING_SCHEDULE", "SUPPRESSED", "STALE"}


def message_log_event(channel: str, outcome: str) -> str | None:
    """The old event_type of one real attempt; None for attempts that never reached a provider."""
    if channel == "voice":
        if outcome in ("STARTED", "ENDED"):
            return "CALL_INITIATED"
        return "CALL_FAILED" if outcome == "FAILED" else None
    return TEXT_EVENTS.get(outcome)


def message_log_row(a: ReminderAttempt, q: ReminderQueue, *, retry: bool = False) -> dict[str, Any] | None:
    event = message_log_event(a.channel, a.outcome)
    if a.dry_run or event is None:
        return None
    client_id = q.old_client_id or q.group_key
    return {
        "log_id": str(a.id),
        "client_id": client_id,
        "client_name": _name(client_id, str((q.invoice_snapshot or {}).get("payer") or "")),
        "channel": (a.channel or "").upper(),
        "event_type": event,
        "status": a.outcome,
        "timestamp": _iso(a.finished_at or a.started_at),
        "error_message": a.error_text or a.error_code or "",
        "trigger_source": "MANUAL" if q.manual else "RETRY" if retry else "ENGINE",
        "message_id": a.provider_message_id or "",
        "message_text": a.message_text or "",
    }


def daily_run_row(cycle: EngineCycle, rows: list[ReminderQueue]) -> dict[str, Any]:
    live = [r for r in rows if r.status != "STALE"]
    totals: dict[str, float] = {}
    for r in live:
        totals.setdefault(r.group_key, float((r.invoice_snapshot or {}).get("total") or 0))
    queued = [r for r in live if r.status not in NOT_QUEUED]

    def count(channel: str, kind: str) -> int:
        return sum(1 for r in queued if r.kind == kind and (r.channel or "") == channel)

    def with_code(match) -> list[ReminderQueue]:  # type: ignore[no-untyped-def]
        return [r for r in live if r.reason_code and match(r.reason_code)]

    no_contact = {r.group_key: r for r in with_code(lambda c: c.startswith("NO_") and c != "NO_APPROVAL")}
    built = cycle.built_at or cycle.start_at
    return {
        "run_date": cycle.start_at.astimezone(ZoneInfo("Asia/Manila")).date().isoformat(),
        "run_timestamp": _iso(built),
        "total_processed": len(totals),
        "total_outstanding": round(sum(totals.values()), 2),
        "email_queued": count("email", "TEXT"),
        "sms_queued": count("sms", "TEXT"),
        "viber_queued": count("viber", "TEXT"),
        "voice_queued": sum(1 for r in queued if r.kind == "CALL"),
        "skipped_cooldown": 0,
        "skipped_multibranch": len({r.group_key for r in with_code(lambda c: c == "PDF_ONLY")}),
        "skipped_salesperson": len({r.group_key for r in with_code(lambda c: c == "NOT_SALES_TEAM")}),
        "no_contact_count": len(no_contact),
        "no_contact_amount": round(sum(totals.get(k, 0.0) for k in no_contact), 2),
        "no_contact_details": "[]",
        "email_only_count": 0,
        "email_only_amount": 0,
        "email_only_details": "[]",
    }


def retry_attempt_ids(attempts: list[ReminderAttempt]) -> set[int]:
    """The second call to the same client in a cycle is the retry (the first one of each queue row is not)."""
    seen: dict[int, int] = {}
    out: set[int] = set()
    for a in sorted(attempts, key=lambda x: (x.started_at, x.id)):
        if a.channel != "voice":
            continue
        seen[a.queue_id] = seen.get(a.queue_id, 0) + 1
        if seen[a.queue_id] > 1:
            out.add(a.id)
    return out


def batch_row(b: Any) -> dict[str, Any]:
    """One approval batch in the shape of n8n's approval_batches table (clients as JSON text)."""
    import json

    return {
        "batch_id": b.batch_id,
        "approved_at": _iso(b.approved_at),
        "approved_by": b.approved_by,
        "source": b.source,
        "note": b.note or "",
        "client_count": b.client_count,
        "balance_at_approval": float(b.balance_at_approval) if b.balance_at_approval is not None else None,
        "overdue_at_approval": float(b.overdue_at_approval) if b.overdue_at_approval is not None else None,
        "clients_json": json.dumps(b.clients or []),
    }
