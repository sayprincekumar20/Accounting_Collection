"""Manual contacts: AR texts or calls one client right now from Clients -> Contact (Prince, 15 Dec 2026).

Any client with an open balance, on the channel AR picks, for the invoices AR ticks (all by default). A fresh statement PDF
of those invoices, dated today, is made and kept as a "manual" PDF: it never replaces the PDF Accounting approved for the
automation. The contact is a reminder row marked manual, so it goes through the same senders, delivery receipts, Grace's
call reports and the timeline, but the automation never counts it, retries it, falls back to another channel or rebuilds
it, and the weekly text and call still go out as planned. Every guard stays on: the global kill switch, the live-sending
switch, paused channels, provider limits and WhatsApp's template rule. Manual contacts follow no schedule or calling
hours: AR may text or call at any time (Prince, 15 Dec). An open promise or
escalation is shown as a warning and AR must confirm it before anything is sent.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.client_tables import ClientTables
from app.config import Settings
from app.domain.common import num, s
from app.domain.cycle import cycle_start
from app.domain.groups import company_key
from app.domain.statement import invoice_status, selected_invoices
from app.engine.delivery import Sender, _statement_file, deliver_text
from app.engine.guard import SendBlocked, check_send
from app.engine.voice import Caller, _start
from app.models import EngineCycle, Escalation, FeatureSwitch, Promise, ReminderEvent, ReminderQueue
from app.senders import gdrive
from app.services.statements import ClientNotFound, confirm_statement, current_statement
from app.storage import LocalStatementStore

MNL = ZoneInfo("Asia/Manila")
TEXT_CHANNELS = ("sms", "viber", "whatsapp", "email")
CHANNELS = (*TEXT_CHANNELS, "voice")
LABEL = {"sms": "SMS", "viber": "Viber", "whatsapp": "WhatsApp", "email": "Email", "voice": "Call"}


class ManualRefused(Exception):
    """Nothing was sent: `code` says why, the message is for AR."""

    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.detail = code, detail


@dataclass
class Selection:
    row: dict[str, Any]
    invoices: list[dict[str, Any]]
    today: str


def _client(tables: ClientTables, client_id: str) -> dict[str, Any]:
    rows = tables.get_rows("clients", "client_id", client_id)
    if not rows:
        raise ManualRefused("NOT_FOUND", "This client has no open balance any more.")
    return rows[0]


def _select(tables: ClientTables, client_id: str, excluded: list[str], now: datetime) -> Selection:
    row = _client(tables, client_id)
    today = now.astimezone(MNL).date().isoformat()
    invoices = [
        {
            "number": s(i.get("invoice_number")), "branch": s(i.get("_branch")), "due_date": s(i.get("due_date"))[:10],
            "balance": round(num(i.get("balance")), 2), "status": invoice_status(i, today),
        }
        for i in selected_invoices(row, excluded)
    ]  # fmt: skip
    return Selection(row, invoices, today)


def warnings(session: Session, client_id: str, row: dict[str, Any], now: datetime) -> list[dict[str, str]]:
    """The open promises and escalations of this client: AR must see them and confirm before sending."""
    keys = {
        company_key(client_id),
        s(row.get("client_name")).strip().lower(),
        s(row.get("parent_name")).strip().lower(),
    }
    keys -= {""}
    today = now.astimezone(MNL).date()
    out = []
    for p in session.scalars(select(Promise).where(Promise.company_key.in_(keys), Promise.status == "open")):
        if p.promise_date >= today:
            out.append({"kind": "promise", "text": f"Open promise to pay by {p.promise_date.isoformat()}"})
    # Only an escalation AR has not resolved yet: a resolved one still pauses this week's automatic reminders, but it is
    # no reason to warn before a manual contact.
    open_esc = select(Escalation.id).where(
        Escalation.company_key.in_(keys),
        Escalation.status != "resolved",
        Escalation.created_at >= cycle_start(now),
    )
    if session.scalars(open_esc).first() is not None:
        out.append({"kind": "escalation", "text": "Open escalation: the AR team is handling this client"})
    return out


def preview(
    session: Session, tables: ClientTables, client_id: str, excluded: list[str], now: datetime
) -> dict[str, Any]:
    """What AR reviews before sending: the client, its contacts, every open invoice (ticked or not), the totals of the
    ticked ones, and any warning. Sends nothing, stores nothing."""
    every = _select(tables, client_id, [], now)
    picked = {(i["number"], i["branch"]) for i in _select(tables, client_id, excluded, now).invoices}
    row = every.row
    chosen = [i for i in every.invoices if (i["number"], i["branch"]) in picked]
    return {
        "client_id": client_id, "client_name": s(row.get("client_name")), "contact_person": s(row.get("contact_person")),
        "phone": s(row.get("phone")), "email": s(row.get("email")),
        "invoices": [i | {"selected": (i["number"], i["branch"]) in picked} for i in every.invoices],
        "total": round(sum(i["balance"] for i in chosen), 2),
        "overdue": round(sum(i["balance"] for i in chosen if i["status"] == "OVERDUE"), 2),
        "warnings": warnings(session, client_id, row, now),
        "can_call_now": True,  # manual contacts follow no calling hours (Prince, 15 Dec)
    }  # fmt: skip


def _cycle(session: Session, now: datetime) -> EngineCycle:
    """This week's cycle (the automation's): opened here when the queue builder has not run yet this week."""
    start = cycle_start(now)
    cycle = session.scalar(select(EngineCycle).where(EngineCycle.start_at == start))
    if cycle is None:
        cycle = EngineCycle(start_at=start, end_at=start + timedelta(days=7), status="open")
        session.add(cycle)
        session.flush()
    return cycle


def _snapshot(sel: Selection) -> dict[str, Any]:
    row = sel.row
    invoices = [
        {
            "number": i["number"], "balance": i["balance"], "due_date": i["due_date"], "rule_due_date": i["due_date"],
            "customer_name": i["branch"], "overdue": i["status"] == "OVERDUE", "text": True, "call": True, "pdf": True,
        }
        for i in sel.invoices
    ]  # fmt: skip
    return {
        "payer": s(row.get("client_name")), "person": s(row.get("contact_person")), "mobile": s(row.get("phone")),
        "email": s(row.get("email")), "branch_count": len({i["branch"] for i in sel.invoices}), "invoices": invoices,
        "total": round(sum(i["balance"] for i in sel.invoices), 2),
        "overdue_total": round(sum(i["balance"] for i in sel.invoices if i["status"] == "OVERDUE"), 2),
        # A number, not the database's Decimal: the snapshot is stored as JSON (16 Dec: every manual send failed on it).
        "credit_limit": float(row["credit_limit"]) if row.get("credit_limit") is not None else None,
        "credit_terms": s(row.get("credit_terms")), "manual": True,
    }  # fmt: skip


def _mode(session: Session) -> str:
    switch = session.get(FeatureSwitch, "wave4.reminders")
    return switch.mode if switch else "missing"


def send(
    session: Session,
    settings: Settings,
    tables: ClientTables,
    store: LocalStatementStore,
    *,
    client_id: str,
    channel: str,
    excluded: list[str],
    requested_by: str,
    confirmed_warnings: bool,
    sender: Sender,
    caller: Caller | None,
    now: datetime | None = None,
    http: Any = None,
) -> dict[str, Any]:
    """Send one manual text, or place one manual Grace call, now. Raises ManualRefused when nothing was sent."""
    now = now or datetime.now(UTC)
    who = requested_by.strip()[:80]
    if not who:
        raise ManualRefused("NO_NAME", "Type your name first: every manual contact records who made it.")
    if channel not in CHANNELS:
        raise ManualRefused("BAD_CHANNEL", f"Unknown channel: {channel}")
    if _mode(session) != "core":
        raise ManualRefused(
            "ENGINE_OFF", "The reminder engine is not live, so nothing can be sent from here."
        )
    sel = _select(tables, client_id, excluded, now)
    if not sel.invoices:
        raise ManualRefused("NO_INVOICE", "Tick at least one invoice.")
    found = warnings(session, client_id, sel.row, now)
    if found and not confirmed_warnings:
        raise ManualRefused("CONFIRM_WARNINGS", "Confirm the warnings first.", warnings=found)
    to = s(sel.row.get("email")) if channel == "email" else s(sel.row.get("phone"))
    if not to:
        raise ManualRefused(
            "NO_CONTACT", f"This client has no {'email address' if channel == 'email' else 'mobile number'}."
        )
    try:
        check_send(session, channel, settings)
    except SendBlocked as exc:
        raise ManualRefused(exc.code, f"Not sent: {exc}") from exc
    if channel == "voice":
        if caller is None or not getattr(caller, "can_call", lambda: True)():
            raise ManualRefused("NO_VOICE_PROVIDER", "Grace is not set up to call.")

    # The fresh PDF of the ticked invoices, dated today: a manual PDF, never the one Accounting approved.
    try:
        data = current_statement(tables, client_id, excluded, now)
    except (ClientNotFound, ValueError) as exc:
        raise ManualRefused("NO_INVOICE", "Tick at least one invoice.") from exc
    statement, _ = confirm_statement(
        session, store, data, client_id=client_id, actor=who, now=now, source="manual"
    )
    if channel == "whatsapp" and settings.whatsapp_template_media == "drive" and not statement.drive_file_id:
        if gdrive.configured(settings):
            from app.services.statement_pdf import statement_filename

            name = statement_filename(statement.client_name, statement.as_of)
            statement.drive_file_id = gdrive.upload(settings, name, store.read(statement.file_key), http=http)
            session.commit()

    snap = _snapshot(sel)
    row = ReminderQueue(
        cycle_id=_cycle(session, now).id, group_key=client_id, old_client_id=client_id,
        parent_key=snap["payer"].strip().lower(), contact_number=s(sel.row.get("phone")) or None,
        contact_email=s(sel.row.get("email")) or None, kind="CALL" if channel == "voice" else "TEXT", channel=channel,
        status="PROCESSING", claimed_at=now, reason=f"Manual {LABEL[channel]} by {who}", invoice_snapshot=snap,
        statement_id=statement.id, overdue_total=snap["overdue_total"], priority=0, manual=True, requested_by=who,
    )  # fmt: skip
    session.add(row)
    session.flush()
    session.add(
        ReminderEvent(
            queue_id=row.id, event="MANUAL", reason_code="MANUAL",
            detail={"by": who, "channel": channel, "invoices": [i["number"] for i in sel.invoices],
                    "warnings_confirmed": [w["text"] for w in found]},
        )
    )  # fmt: skip
    session.commit()
    try:
        if channel == "voice":
            result = _start(session, row, now, caller, actor=who)  # type: ignore[arg-type]
            text = {"STARTED": "Grace is calling the client now.", "MISSED": "The call could not be started.",
                    "BLOCKED": "The call was blocked. Nothing was called."}  # fmt: skip
        else:
            result = deliver_text(
                session, row, settings, now, sender, _statement_file(session, settings, row)
            )
            text = {"SENT": f"{LABEL[channel]} sent.", "UNKNOWN": "It may have been sent: check the timeline before sending again.",
                    "BLOCKED": "Not sent.", "FAILED": f"{LABEL[channel]} failed.", "REFUSED": "Not sent."}  # fmt: skip
    except Exception as exc:  # never leave AR with a bare error or the row stuck in PROCESSING
        session.rollback()
        row = session.get(ReminderQueue, row.id)
        row.status, row.reason_code, row.reason = "FAILED", "SEND_ERROR", f"Not sent: {exc}"[:300]
        session.add(
            ReminderEvent(
                queue_id=row.id, event="FAILED", reason_code="SEND_ERROR", detail={"error": str(exc)[:300]}
            )
        )
        session.commit()
        raise ManualRefused("SEND_ERROR", f"Not sent: {exc}"[:300]) from exc
    session.refresh(row)
    reply = text.get(result, result)
    if row.status == "FAILED" and row.reason:
        reply = f"{reply} {row.reason}"
    return {
        "result": result, "message": reply, "queue_id": row.id, "status": row.status, "statement_id": statement.id,
        "total": snap["total"], "invoices": [i["number"] for i in sel.invoices],
    }  # fmt: skip
