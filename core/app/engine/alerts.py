"""Dashboard alerts. One row per key; raise again to count it, resolve what is no longer true."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EngineAlert


def raise_alert(
    session: Session,
    *,
    key: str,
    severity: str,
    category: str,
    title: str,
    detail: str = "",
    affected: str = "",
    fix: str = "",
    reopen: bool = True,
) -> EngineAlert:
    now = datetime.now(UTC)
    row = session.scalar(select(EngineAlert).where(EngineAlert.key == key))
    if row is None:
        row = EngineAlert(key=key, first_seen=now, occurrences=0)
        session.add(row)
    elif row.status == "resolved":
        if not reopen:  # a person dismissed it: it stays dismissed
            return row
        row.status, row.resolved_at, row.resolved_by, row.first_seen, row.occurrences = (
            "open",
            None,
            None,
            now,
            0,
        )
    row.severity, row.category, row.title = severity, category, title[:300]
    row.detail, row.affected, row.suggested_fix = detail, affected[:300], fix[:500]
    row.last_seen = now
    row.occurrences = (row.occurrences or 0) + 1
    session.flush()
    return row


def resolve_missing(session: Session, category: str, active_keys: set[str], actor: str = "engine") -> int:
    """Resolve every open alert of the category whose key is not in active_keys."""
    n = 0
    for row in session.scalars(
        select(EngineAlert).where(EngineAlert.category == category, EngineAlert.status == "open")
    ):
        if row.key not in active_keys:
            row.status, row.resolved_at, row.resolved_by = "resolved", datetime.now(UTC), actor
            n += 1
    session.flush()
    return n
