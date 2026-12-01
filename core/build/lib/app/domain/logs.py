"""One row of the assistant audit log / browser error reports, as n8n workflow 24_Dashboard_Log stores it.
Port of that workflow's column mapping (same truncations). Data only."""

from datetime import UTC, datetime
from typing import Any

from app.domain.common import dumps, s
from app.domain.issues import manila_iso


def _text(value: Any) -> str:
    """String(value || ''): empty when missing; an object is written as JSON text."""
    if isinstance(value, str):
        return value
    if value is None or value is False or value == 0:
        return ""
    return dumps(value)


def log_row(body: dict[str, Any], now: datetime) -> dict[str, str]:
    args = body.get("args")
    return {
        "timestamp": s(body.get("timestamp") or manila_iso(now))[:40],
        "user_name": s(body.get("user_name"))[:80],
        "session_id": s(body.get("session_id"))[:80],
        "page": s(body.get("page"))[:200],
        "action_id": s(body.get("action_id"))[:60],
        "kind": s(body.get("kind"))[:30],
        # the dashboard sends the arguments as JSON text; an object is written as JSON too
        "args": _text(args)[:2000],
        "status": s(body.get("status"))[:30],
        "result_summary": s(body.get("result_summary"))[:500],
    }


def logged_at(row: dict[str, str], now: datetime) -> datetime:
    """When the line happened: the time the dashboard stamped it with, or now."""
    try:
        return datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return now
