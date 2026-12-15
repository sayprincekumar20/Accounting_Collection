"""Email bounces: read delivery-failure notices from the accounting mailbox and remember each once.
A bounced address is not used for reminders and its group appears in Contacts to Fix until the address changes in Zoho."""

import html
import re
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CrmContact, EmailBounce, EngineCycle, ReminderQueue

ADDRESS = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
OURS = re.compile(r"rareglobalfood\.com$|mailer-daemon|postmaster|no-?reply", re.IGNORECASE)


def parse_bounce(*, message_id: str, subject: str, snippet: str, internal_ms: int) -> dict[str, Any] | None:
    """A permanent failure with the failed address, or None (temporary, ours, or no address found)."""
    snip = html.unescape(snippet or "")
    address = next((a for a in ADDRESS.findall(snip) if not OURS.search(a)), "").lower()
    code, reason = "failed", "Delivery failed"
    if re.search(
        r"couldn.t be found|wasn.t found|doesn.t exist|does not exist|5\.1\.1|unknown user|no such user|invalid (address|recipient)|user unknown",
        snip,
        re.I,
    ):
        code, reason = "not_found", "Address not found (the mailbox does not exist)"
    elif re.search(r"blocked|rejected|policy|spam|5\.7\.", snip, re.I):
        code, reason = "blocked", "Blocked by the recipient mail server"
    elif re.search(r"mailbox.{0,20}full|over quota|quota exceeded|5\.2\.2", snip, re.I):
        code, reason = "mailbox_full", "Mailbox full"
    temporary = code == "failed" and re.search(r"temporar|try again later|delayed|4\.\d\.\d", snip, re.I)
    if not address or temporary:
        return None
    when = datetime.fromtimestamp(internal_ms / 1000, UTC) if internal_ms else datetime.now(UTC)
    return {
        "message_id": message_id, "address": address, "reason_code": code, "reason": reason,
        "subject": (subject or "")[:200], "detail": snip[:400], "bounced_at": when,
    }  # fmt: skip


def fall_back_after_bounce(session: Session, parsed: dict[str, Any]) -> int:
    """A reminder email to this address that went out this cycle before the bounce: try the next channel the same week
    (Viber, SMS, then WhatsApp; needs a mobile, else it is marked failed). Returns how many reminders moved on."""
    from app.engine.delivery import fallback

    cycle_id = session.scalar(select(EngineCycle.id).order_by(EngineCycle.start_at.desc()).limit(1))
    if cycle_id is None:
        return 0
    rows = session.scalars(
        select(ReminderQueue).where(
            ReminderQueue.cycle_id == cycle_id,
            ReminderQueue.manual.is_(False),
            ReminderQueue.kind == "TEXT",
            ReminderQueue.channel == "email",
            ReminderQueue.status.in_(("SENT", "DELIVERED")),
            func.lower(ReminderQueue.contact_email) == parsed["address"],
        )
    ).all()
    moved = 0
    for row in rows:
        if row.sent_at is not None and row.sent_at > parsed["bounced_at"]:
            continue  # the bounce is about an earlier email, not this reminder
        if fallback(session, row, "EMAIL_BOUNCED") == "FALLBACK":
            moved += 1
    return moved


def record_bounce(session: Session, parsed: dict[str, Any]) -> bool:
    """True when it was new."""
    if session.get(EmailBounce, parsed["message_id"]) is not None:
        return False
    contact = session.scalar(
        select(CrmContact).where(func.lower(CrmContact.email) == parsed["address"]).limit(1)
    )
    session.add(
        EmailBounce(
            **parsed,
            contact_id=contact.id if contact else None,
            account_id=contact.account_id if contact else None,
        )
    )
    session.flush()
    return True


class Mailbox(Protocol):
    def configured(self) -> bool: ...
    def bounce_messages(self, since_days: int) -> list[dict[str, Any]]: ...


def poll_bounces(session: Session, mail: Mailbox, since_days: int = 14) -> dict[str, Any]:
    if not mail.configured():
        return {"skipped": "gmail not configured"}
    items = mail.bounce_messages(since_days)
    new = fell_back = 0
    for m in items:
        parsed = parse_bounce(
            message_id=str(m["id"]),
            subject=m.get("subject", ""),
            snippet=m.get("snippet", ""),
            internal_ms=int(m.get("internal_ms") or 0),
        )
        if parsed and record_bounce(session, parsed):
            new += 1
            fell_back += fall_back_after_bounce(session, parsed)
    session.commit()
    return {"seen": len(items), "recorded": new, "fell_back": fell_back}


def bounced_addresses(session: Session) -> dict[str, str]:
    """address -> reason, for the addresses that bounced."""
    return {b.address: b.reason for b in session.scalars(select(EmailBounce))}
