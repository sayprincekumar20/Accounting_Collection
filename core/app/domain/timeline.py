"""One client's conversation: every message, reminder, call, AI draft, promise and escalation of its company, in time order,
with who wrote it and its status now. Read-only."""

import re
from typing import Any

from app.models import ClientMessage

# Reminder wording used by the reminder engine and, before it, by n8n (imported history carries no author).
_REMINDER = re.compile(
    r"^\s*(overdue balance reminder|hi\b.{0,80}\boverdue\b|good day\b.{0,120}\boverdue\b)", re.I | re.S
)


def author_of(m: ClientMessage) -> str:
    """Who wrote a stored message: as recorded, else worked out (older rows)."""
    if m.author:
        return m.author
    if m.direction == "in":
        return "grace" if m.channel == "voice" else "client"
    if m.source == "ar":
        return "ar"
    return "reminder" if _REMINDER.search(m.body or "") else "ai"


__all__ = ["author_of", "Any"]
