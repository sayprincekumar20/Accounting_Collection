"""WhatsApp rules shared by the reminder engine and the AR team's template button: the 24-hour window and the words of
the approved template."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ClientMessage, Statement

WINDOW = timedelta(hours=24)
# The approved template's text. The template in Twilio must say exactly this, with the statement PDF as its media.
TEMPLATE_BODY = (
    "Hello {{1}}, as of {{5}} your account statement from Rare Global Food Trading Corp. shows: "
    "Overdue balance: PHP {{2}}. Current balance: PHP {{3}}. Total balance: PHP {{4}}. "
    "Please see the attached statement for details."
)


def window_open(session: Session, company_key: str, now: datetime) -> bool:
    """True when the client wrote to us on WhatsApp in the last 24 hours: free text may be sent."""
    return (
        session.scalar(
            select(ClientMessage.id)
            .where(
                ClientMessage.company_key == company_key,
                ClientMessage.channel == "whatsapp",
                ClientMessage.direction == "in",
                ClientMessage.occurred_at >= now - WINDOW,
            )
            .limit(1)
        )
        is not None
    )


def _amount(v: str) -> str:
    v = str(v or "").replace("PHP", "").strip()
    return "0.00" if v in ("", "-") else v


def _long_date(as_of: str) -> str:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(as_of, fmt)
        except ValueError:
            continue
        return f"{d.strftime('%B')} {d.day}, {d.year}"
    return as_of


def template_variables(st: Statement, name: str, *, media: str) -> dict[str, str]:
    """{{1}} name, {{2}} overdue, {{3}} current, {{4}} total, {{5}} as-of date, {{6}} the PDF link token."""
    return {"1": name or st.client_name, "2": _amount(st.overdue), "3": _amount(st.current), "4": _amount(st.total),
            "5": _long_date(st.as_of), "6": media}  # fmt: skip


def template_text(v: dict[str, Any]) -> str:
    """The message as the client reads it, for the conversation log."""
    out = TEMPLATE_BODY
    for k in ("1", "2", "3", "4", "5"):
        out = out.replace("{{" + k + "}}", str(v.get(k, "")))
    return out
