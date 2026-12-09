"""What an agent needs to know about one client, built from stored facts only (no database, no Zoho)."""

from datetime import date
from typing import Any

NOTE_MAX = 1200
LAST_MESSAGES = 10
LAST_CYCLES = 3


def mark_promise_status(promise: dict[str, Any], *, paid: bool, today: date) -> str:
    """kept = the money arrived; broken = the date passed unpaid; open = the date is still ahead."""
    if paid:
        return "kept"
    return "broken" if promise["promise_date"] < today else "open"


def _newest_first(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(messages, key=lambda m: (m["occurred_at"], m.get("id", 0)), reverse=True)


def build_note(
    messages: list[dict[str, Any]],
    promises: list[dict[str, Any]],
    escalations: list[dict[str, Any]],
    *,
    today: date,
) -> str:
    parts: list[str] = []
    kept = sum(1 for p in promises if p["status"] == "kept")
    broken = sum(1 for p in promises if p["status"] == "broken")
    if kept or broken:
        parts.append(f"Promises: {kept} kept, {broken} broken.")
    open_esc = [e for e in escalations if e["status"] != "resolved"]
    for e in open_esc[:5]:
        parts.append(f"Open case ({e.get('channel', '')}): {e['reason']}.")
    latest = _newest_first(messages)[:1]
    if latest:
        m = latest[0]
        parts.append(
            f"Last message: {m['direction']} on {m['channel']}, {m['occurred_at'].date().isoformat()}."
        )
    return " ".join(parts)[:NOTE_MAX]


def build_context(
    *,
    scope: dict[str, Any],
    messages: list[dict[str, Any]],
    promises: list[dict[str, Any]],
    escalations: list[dict[str, Any]],
    history: list[dict[str, Any]],
    note: str,
    today: date,
) -> dict[str, Any]:
    open_promises = [p for p in promises if p["status"] == "open" and p["promise_date"] >= today]
    latest_open = max(open_promises, key=lambda p: p["promise_date"]) if open_promises else None
    newest_history = sorted(history, key=lambda h: h["cycle_start"], reverse=True)[:LAST_CYCLES]
    return {
        "scope": scope,
        "reply_context": scope.get("reply_context"),
        "open_promise": latest_open,
        "last_messages": _newest_first(messages)[:LAST_MESSAGES],
        "history": newest_history,
        "escalations_open": [e for e in escalations if e["status"] != "resolved"],
        "note": note,
        "as_of": today.isoformat(),
    }
