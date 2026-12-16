"""Sending one queued text, and what happens next: retry, fallback, unknown outcomes, delivery receipts.

Nothing here talks to a provider directly: a sender object does, and shadow rows always get the DryRunTransport, which
reaches nobody. A real sender is used only after engine.guard.check_send passes (outbound lock, kill switch, pauses).

Safety rules enforced here:
- a row is sent only from PROCESSING (claimed through engine.limits, so the daily limit applies);
- a row with an attempt that went out, may have gone out, or was a dry run is never sent again;
- an outcome we cannot be sure of (timeout after the provider may have accepted) is UNKNOWN and never resent by itself."""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.composer import compose
from app.engine.guard import SendBlocked, check_send
from app.engine.limits import claim_for_send, release_quota_waiters
from app.models import FeatureSwitch, ReminderAttempt, ReminderEvent, ReminderQueue
from app.services.whatsapp import template_text, template_variables, window_open

log = logging.getLogger("engine.delivery")
RETRY_WAITS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
STUCK_AFTER = timedelta(minutes=10)
# What to try when a channel fails for good. Copied from n8n workflow 09 (switched off there).
FALLBACKS: dict[str, tuple[str, ...]] = {
    "email": ("viber", "sms", "whatsapp"),
    "sms": ("viber", "whatsapp"),
    "viber": ("whatsapp",),
}
NEEDS_FILE = {"viber", "whatsapp", "email"}  # the statement PDF goes as a file on these
WENT_OUT = ("SENT", "UNKNOWN", "DRY_RUN")


@dataclass
class SendResult:
    outcome: str  # SENT | DRY_RUN | RETRY | FAILED | UNKNOWN | BLOCKED
    provider: str
    provider_message_id: str | None = None
    http_status: int | None = None
    error_code: str | None = None
    error_text: str | None = None
    thread_id: str | None = None  # email: the Gmail thread the message started


@dataclass
class StatementFile:
    filename: str
    content: bytes
    statement_id: int = 0


class Sender(Protocol):
    def send(
        self, *, channel: str, to: str, text: str, statement: StatementFile | None, ref: str, **kw: Any
    ) -> SendResult: ...


class DryRunTransport:
    """Shadow mode: says what would have been sent and sends nothing. Imports no provider code."""

    def send(
        self, *, channel: str, to: str, text: str, statement: StatementFile | None, ref: str, **kw: Any
    ) -> SendResult:
        return SendResult("DRY_RUN", "dryrun", provider_message_id=f"dry-{ref}")


class ProviderSender:
    """The real path. Today only SMS (text) is wired; channels that must carry the PDF as a file are blocked until their
    provider can send files (a cutover task). Never reached while the outbound lock is on."""

    def __init__(self, settings: Settings, http: Any = None) -> None:
        self.settings, self.http = settings, http

    def can_send(self, channel: str) -> bool:
        if channel == "whatsapp":  # the provider fetches the file from a short-lived address of ours
            return bool(self.settings.public_base_url and self.settings.service_api_key)
        return channel in ("sms", "viber", "email")

    def send(
        self, *, channel: str, to: str, text: str, statement: StatementFile | None, ref: str,
        template_vars: dict[str, str] | None = None,
    ) -> SendResult:  # fmt: skip
        if not self.can_send(channel):
            return SendResult("BLOCKED", "none", error_code="NO_FILE_SUPPORT",
                              error_text=f"{channel} cannot send the statement file yet")  # fmt: skip
        if channel in NEEDS_FILE and statement is None:
            return SendResult("BLOCKED", "none", error_code="NO_STATEMENT",
                              error_text="no confirmed statement PDF to attach")  # fmt: skip
        provider = {"email": "gmail", "whatsapp": "twilio"}.get(channel, "telerivet")
        from app.senders.twilio_whatsapp import TemplateNotSet

        if template_vars is not None and "6" in template_vars and not template_vars["6"]:
            return SendResult("FAILED", provider, error_code="WA_NO_DRIVE_COPY",
                              error_text="the statement has no Google Drive copy for the template's PDF link")  # fmt: skip
        try:
            out = self._dispatch(channel, to, text, statement, template_vars)
        except TemplateNotSet as exc:
            return SendResult("FAILED", provider, error_code="WA_TEMPLATE_NOT_SET", error_text=str(exc))
        except RuntimeError as exc:  # a provider setting is missing on this service: nothing left, say which
            return SendResult("FAILED", provider, error_code="NOT_CONFIGURED", error_text=str(exc)[:300])
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            return SendResult(
                "RETRY" if code == 429 or code >= 500 else "FAILED",
                provider,
                http_status=code,
                error_code=f"HTTP_{code}",
            )
        except (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout) as exc:
            return SendResult("RETRY", provider, error_code="NETWORK_BEFORE_SEND", error_text=str(exc)[:200])
        except httpx.TransportError as exc:  # it may have been accepted before the line broke: do not guess
            return SendResult("UNKNOWN", provider, error_code="TIMEOUT_AFTER_SEND", error_text=str(exc)[:200])
        return SendResult(
            "SENT",
            provider,
            provider_message_id=out.get("provider_id") or None,
            thread_id=out.get("thread_id") or None,
        )

    def _dispatch(
        self, channel: str, to: str, text: str, statement: StatementFile | None,
        template_vars: dict[str, str] | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        s, file = self.settings, (statement.filename, statement.content) if statement else None
        if channel == "email":
            from app.senders.gmail_send import send_email

            return send_email(s, to=to, subject="Statement of account", text=text, attachment=file, reply=False,
                              http=self.http)  # fmt: skip
        if channel == "whatsapp":
            from app.senders.twilio_whatsapp import send_whatsapp
            from app.services.statement_link import sign

            assert statement is not None
            if template_vars is not None:  # outside the client's 24-hour window: the approved template
                from app.senders.twilio_whatsapp import send_whatsapp_template
                from app.services.statement_link import media_token

                if "6" not in template_vars:  # the backend's own signed PDF link
                    token = media_token(s.service_api_key, statement.statement_id, datetime.now(UTC))
                    template_vars = template_vars | {"6": token}
                return send_whatsapp_template(s, phone=to, variables=template_vars, http=self.http)
            exp, sig = sign(s.service_api_key, statement.statement_id, datetime.now(UTC))
            url = f"{s.public_base_url.rstrip('/')}/v1/webhooks/media/statement/{statement.statement_id}?exp={exp}&sig={sig}"
            return send_whatsapp(s, phone=to, text=text, media_url=url, http=self.http)
        from app.senders.telerivet import send_text

        return send_text(s, channel=channel, phone=to, text=text, file=file if channel == "viber" else None,
                         http=self.http)  # fmt: skip


def _event(session: Session, row: ReminderQueue, event: str, code: str | None = None, **detail: Any) -> None:
    session.add(ReminderEvent(queue_id=row.id, event=event, reason_code=code, detail=detail))


def _attempts(session: Session, row: ReminderQueue) -> list[ReminderAttempt]:
    return list(
        session.scalars(
            select(ReminderAttempt).where(ReminderAttempt.queue_id == row.id).order_by(ReminderAttempt.id)
        )
    )


def fallback(session: Session, row: ReminderQueue, code: str) -> str:
    """Move a reminder to its next channel (or mark it failed when none is left). Also used when an email bounces."""
    return _fallback(session, row, code)


def _fallback(session: Session, row: ReminderQueue, code: str) -> str:
    if row.manual:  # AR chose this channel: no other channel is tried by itself
        row.status, row.reason_code, row.reason = "FAILED", code[:40], f"{row.channel} failed ({code})"
        _event(session, row, "FAILED", code[:40])
        session.commit()
        return "FAILED"
    prior = _attempts(session, row)
    tried = {a.channel for a in prior} | {row.channel}
    primary = (
        prior[0].channel if prior else row.channel
    )  # the chain belongs to the channel the row started on
    has_mobile = len(re.sub(r"\D", "", row.contact_number or "")) >= 10
    for nxt in FALLBACKS.get(primary or "", ()):
        if nxt not in tried and has_mobile:
            _event(session, row, "FALLBACK", code, **{"from": row.channel, "to": nxt})
            row.channel, row.status, row.scheduled_for, row.claimed_at = nxt, "PENDING", None, None
            row.reason_code, row.reason = None, None
            session.commit()
            return "FALLBACK"
    row.status, row.reason_code, row.reason = (
        "FAILED",
        "NO_FALLBACK",
        f"{row.channel} failed ({code}) and no other channel is left",
    )
    _event(session, row, "FAILED", "NO_FALLBACK", last_error=code)
    session.commit()
    return "FAILED"


def _whatsapp_template_vars(
    session: Session, row: ReminderQueue, statement: StatementFile, now: datetime, settings: Settings
) -> dict[str, str] | None:
    """None inside the client's 24-hour window (free text works); the template's variables outside it."""
    from app.models import Statement

    if window_open(session, row.parent_key or "", now):
        return None
    st = session.get(Statement, statement.statement_id)
    if st is None:
        return None
    snap = row.invoice_snapshot or {}
    v = template_variables(st, str(snap.get("person") or snap.get("payer") or ""), media="")
    v.pop("6")  # the backend's PDF link is signed at the moment of sending
    if settings.whatsapp_template_media == "drive":  # temporary: template v3 reads the Drive copy through n8n
        v["6"] = st.drive_file_id or ""
    return v


def _remember_thread(session: Session, row: ReminderQueue, res: SendResult, text: str, now: datetime) -> None:
    """Remember the Gmail thread a reminder email started, so a client's reply in it is known as a reply to our reminder
    and the AI Reply Agent answers it (n8n kept the same list). Not shown again in the conversation: the send is."""
    from app.services.context import add_message

    add_message(
        session, actor="engine", client_id=row.old_client_id or row.group_key,
        data={"channel": "email", "direction": "out", "subject": "Statement of account", "body": text,
              "external_id": f"gmail-{res.provider_message_id or ''}", "thread_id": res.thread_id, "occurred_at": now,
              "source": "reminder", "author": "ar" if row.manual else "reminder", "sent_by": row.requested_by or ""},
    )  # fmt: skip


def deliver_text(
    session: Session,
    row: ReminderQueue,
    settings: Settings,
    now: datetime,
    sender: Sender,
    statement: StatementFile | None = None,
) -> str:
    """Sends one claimed TEXT row. Returns SENT, RETRY, FALLBACK, FAILED, UNKNOWN, BLOCKED or REFUSED."""
    prior = _attempts(session, row)
    if row.status != "PROCESSING" or any(a.outcome in WENT_OUT for a in prior):
        _event(session, row, "REFUSED", "NOT_SENDABLE", status=row.status)
        session.commit()
        return "REFUSED"
    channel = row.channel or ""
    text = compose(channel, row.invoice_snapshot or {})
    to = (row.contact_email if channel == "email" else row.contact_number) or ""
    extra: dict[str, Any] = {}
    if channel == "whatsapp" and statement is not None:
        tvars = _whatsapp_template_vars(session, row, statement, now, settings)
        if tvars is not None:
            extra["template_vars"], text = tvars, template_text(tvars)
    res = sender.send(
        channel=channel, to=to, text=text, statement=statement, ref=f"{row.id}-{len(prior) + 1}", **extra
    )
    if res.outcome == "BLOCKED":
        if row.manual:  # nothing is queued for later: AR sees why and decides
            row.status, row.reason_code, row.reason = "FAILED", res.error_code, (res.error_text or "")[:300]
        else:
            row.status, row.claimed_at = "PENDING", None
        _event(session, row, "BLOCKED", res.error_code, error=res.error_text)
        session.commit()
        return "BLOCKED"
    import hashlib

    session.add(
        ReminderAttempt(
            queue_id=row.id, channel=channel, provider=res.provider, started_at=now, finished_at=now, outcome=res.outcome,
            provider_message_id=res.provider_message_id, http_status=res.http_status, error_code=res.error_code,
            error_text=res.error_text, message_text=text, message_hash=hashlib.sha256(text.encode()).hexdigest(),
            dry_run=res.outcome == "DRY_RUN",
        )
    )  # fmt: skip
    row.attempts = (row.attempts or 0) + 1
    if res.outcome in ("SENT", "DRY_RUN"):
        row.status, row.sent_at = "SENT", now
        _event(
            session,
            row,
            "SENT" if res.outcome == "SENT" else "DRY_RUN_SENT",
            None,
            channel=channel,
            file=statement.filename if statement else None,
        )
        if res.outcome == "SENT" and channel == "email" and res.thread_id:
            _remember_thread(session, row, res, text, now)
        session.commit()
        return "SENT"
    if res.outcome == "UNKNOWN":
        row.status, row.reason_code, row.reason = (
            "UNKNOWN",
            res.error_code,
            "may have been sent: checked by a person, never resent automatically",
        )
        _event(session, row, "UNKNOWN", res.error_code)
        session.commit()
        return "UNKNOWN"
    if res.outcome == "RETRY" and not row.manual:  # manual contacts are never retried (Prince, 15 Dec)
        tries = sum(1 for a in prior if a.outcome == "RETRY" and a.channel == channel)
        if tries < len(RETRY_WAITS):
            row.status, row.scheduled_for, row.claimed_at = "PENDING", now + RETRY_WAITS[tries], None
            _event(
                session,
                row,
                "RETRY_SCHEDULED",
                res.error_code,
                attempt=tries + 1,
                at=row.scheduled_for.isoformat(),
            )
            session.commit()
            return "RETRY"
        return _fallback(session, row, "RETRIES_EXHAUSTED")
    _event(session, row, "FAILED_ATTEMPT", res.error_code, channel=channel)
    return _fallback(session, row, res.error_code or "FAILED")


def apply_receipt(
    session: Session,
    settings: Settings,
    provider_message_id: str,
    status: str,
    now: datetime,
    reason: str | None = None,
) -> str:
    """A delivery receipt from the provider. A late 'failed' never undoes 'delivered'."""
    att = session.scalar(
        select(ReminderAttempt)
        .where(ReminderAttempt.provider_message_id == provider_message_id)
        .order_by(ReminderAttempt.id.desc())
    )
    if att is None:
        return _message_receipt(session, provider_message_id, status, reason)
    row = session.get(ReminderQueue, att.queue_id)
    assert row is not None
    if status == "delivered":
        if row.status == "DELIVERED":
            return "DUPLICATE"
        if row.status != "SENT":
            return "IGNORED"
        row.status, row.locked_at = "DELIVERED", now
        _event(session, row, "DELIVERED", None, channel=att.channel)
        session.commit()
        return "DELIVERED"
    if status == "failed":
        if row.status != "SENT" or att.outcome not in ("SENT",):
            return "IGNORED"
        att.outcome, att.error_code = "FAILED", reason
        _event(session, row, "RECEIPT_FAILED", reason, channel=att.channel)
        return "FALLBACK" if _fallback(session, row, reason or "RECEIPT_FAILED") == "FALLBACK" else "FAILED"
    return "IGNORED"


def _message_receipt(session: Session, provider_message_id: str, status: str, reason: str | None) -> str:
    """A receipt for a message the AR team sent from the dashboard (not a reminder): kept on the message itself."""
    from app.models import ClientMessage

    msg = session.scalar(
        select(ClientMessage)
        .where(ClientMessage.external_id == provider_message_id, ClientMessage.direction == "out")
        .order_by(ClientMessage.id.desc())
    )
    if msg is None:
        return "UNKNOWN_MESSAGE"
    if msg.delivery_status == "delivered":  # a late 'failed' never undoes 'delivered'
        return "DUPLICATE" if status == "delivered" else "IGNORED"
    if status == "delivered":
        msg.delivery_status, msg.delivery_error = "delivered", ""
    elif status == "failed":
        msg.delivery_status, msg.delivery_error = "failed", (reason or "failed")[:200]
    else:
        return "IGNORED"
    session.commit()
    return f"MESSAGE_{status.upper()}"


def reclaim_stuck(session: Session, now: datetime) -> dict[str, int]:
    """A worker that died while PROCESSING: give the row back only if nothing may have gone out, else UNKNOWN."""
    out = {"reclaimed": 0, "unknown": 0}
    rows = session.scalars(
        select(ReminderQueue).where(
            ReminderQueue.status == "PROCESSING", ReminderQueue.claimed_at < now - STUCK_AFTER
        )
    ).all()
    for r in rows:
        if any(a.outcome in WENT_OUT or a.provider_message_id for a in _attempts(session, r)):
            r.status, r.reason_code = "UNKNOWN", "WORKER_CRASH"
            _event(session, r, "UNKNOWN", "WORKER_CRASH")
            out["unknown"] += 1
        elif r.manual:  # a manual contact is never sent again by itself
            r.status, r.reason_code, r.reason = "FAILED", "WORKER_CRASH", "not sent: try again from Clients"
            _event(session, r, "FAILED", "WORKER_CRASH")
        else:
            r.status, r.claimed_at = "PENDING", None
            _event(session, r, "RECLAIMED", "WORKER_CRASH")
            out["reclaimed"] += 1
    session.commit()
    return out


def _manila_day(now: datetime) -> date:
    return now.astimezone(ZoneInfo("Asia/Manila")).date()


def _statement_file(session: Session, settings: Settings, row: ReminderQueue) -> StatementFile | None:
    """The confirmed statement PDF this row points to, for the channels that send it as a file."""
    if row.channel not in NEEDS_FILE or not row.statement_id:
        return None
    from app.models import Statement
    from app.services.statement_pdf import statement_filename
    from app.storage import LocalStatementStore

    st = session.get(Statement, row.statement_id)
    if st is None:
        return None
    try:
        data = LocalStatementStore(settings.statements_dir).read(st.file_key)
    except (OSError, ValueError):
        return None
    return StatementFile(statement_filename(st.client_name, st.as_of), data, st.id)


def release_batch(
    session: Session, settings: Settings, now: datetime, *, real_sender: Sender | None
) -> dict[str, Any]:
    """Sends the PENDING texts that are due: claim (daily limit) then deliver. Shadow rows use the dry-run transport."""
    out: dict[str, Any] = {"sent": 0, "waiting_quota": 0, "blocked": None, "other": 0}
    day = _manila_day(now)
    due = session.scalars(
        select(ReminderQueue)
        .where(
            ReminderQueue.kind == "TEXT", ReminderQueue.status == "PENDING", ReminderQueue.manual.is_(False),
            (ReminderQueue.scheduled_for.is_(None)) | (ReminderQueue.scheduled_for <= now),
        )
        .order_by(ReminderQueue.priority, ReminderQueue.id)
    ).all()  # fmt: skip
    for row in due:
        sender: Sender | None = DryRunTransport() if row.shadow else real_sender
        if not row.shadow:
            try:
                check_send(session, row.channel or "", settings)
            except SendBlocked as exc:
                _event(session, row, "BLOCKED", exc.code)
                session.commit()
                out["blocked"] = out["blocked"] or exc.code
                continue
            if sender is None or not getattr(sender, "can_send", lambda _c: True)(row.channel or ""):
                _event(session, row, "BLOCKED", "NO_FILE_SUPPORT" if sender else "NO_SENDER")
                session.commit()
                out["blocked"] = out["blocked"] or "NO_FILE_SUPPORT"
                continue
        if not claim_for_send(session, row, settings, day):
            out["waiting_quota"] += row.status == "WAITING_QUOTA"
            continue
        assert sender is not None
        res = deliver_text(
            session, row, settings, now, sender, statement=_statement_file(session, settings, row)
        )
        out["sent" if res == "SENT" else "other"] += 1
    return out


def text_release_job(session: Session) -> dict[str, Any]:
    """Scheduler job: only runs when the engine is in shadow or core mode (n8n mode: n8n sends, this does nothing)."""
    from app.config import get_settings

    settings = get_settings()
    switch = session.get(FeatureSwitch, "wave4.reminders")
    mode = switch.mode if switch else "missing"
    if mode not in ("shadow", "core"):
        return {"skipped": f"mode {mode}"}
    now = datetime.now(UTC)
    out = {"reclaim": reclaim_stuck(session, now)}
    sender = ProviderSender(settings) if mode == "core" else None
    return out | release_batch(session, settings, now, real_sender=sender)


def quota_release_job(session: Session) -> dict[str, Any]:
    switch = session.get(FeatureSwitch, "wave4.reminders")
    if (switch.mode if switch else "missing") not in ("shadow", "core"):
        return {"skipped": "mode n8n"}
    return {"released": release_quota_waiters(session)}
