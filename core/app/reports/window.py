"""What happened in one Manila time window (a day or a Monday-Sunday week), from the core's own tables only.

Every event is counted by its own timestamp. Only invoices saved with an approval batch count as collected. Messages
from try_reply runs and dry-run attempts never count. Read-only: nothing is written, sent or changed.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.approvals import company_key
from app.models import (
    ApprovalBatch,
    ClientMessage,
    Escalation,
    Invoice,
    Promise,
    ReminderAttempt,
    ReminderEvent,
    ReminderQueue,
)

MANILA = ZoneInfo("Asia/Manila")
TEST_ACCOUNT = "zoho form test account"


def day_window(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), MANILA).astimezone(UTC)
    return start, start + timedelta(days=1)


def week_window(day: date) -> tuple[datetime, datetime]:
    """Monday 00:00 to the next Monday 00:00 Manila, for the week that holds `day`."""
    monday = day - timedelta(days=day.weekday())
    start = datetime.combine(monday, time(0), MANILA).astimezone(UTC)
    return start, start + timedelta(days=7)


def _money(v: Any) -> float:
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _paid_on(inv: Invoice) -> datetime | None:
    """When the payment happened: Zoho's own last payment date, else when the core saw the balance change."""
    raw = (inv.raw or {}).get("last_payment_date")
    if raw:
        try:
            return datetime.combine(date.fromisoformat(str(raw)[:10]), time(12), MANILA).astimezone(UTC)
        except ValueError:
            pass
    return inv.updated_at


def _approved_invoices(session: Session) -> dict[str, tuple[str, str, float]]:
    """invoice number -> (company key, client name, balance at its latest approval)."""
    out: dict[str, tuple[str, str, float]] = {}
    for b in session.scalars(select(ApprovalBatch).order_by(ApprovalBatch.approved_at)):
        for c in b.clients or []:
            key, name = company_key(str(c.get("client_id") or "")), str(c.get("client_name") or "")
            unticked = {str(x) for x in c.get("excluded") or []}  # left out by Accounting at approval
            for number in unticked:  # a later approval that unticks an invoice takes it back out
                out.pop(number, None)
            for inv in c.get("invoices") or []:
                if inv and inv[0] and str(inv[0]) not in unticked:
                    out[str(inv[0])] = (key, name or key, _money(inv[1]))
    return out


def window_report(
    session: Session, start: datetime, end: datetime, *, include_test: bool = True
) -> dict[str, Any]:
    """include_test=False leaves the ZOHO FORM TEST ACCOUNT out of every figure, row and action (Prince, 16 Dec)."""
    names: dict[str, str] = {}

    def skip(key: str) -> bool:
        return not include_test and TEST_ACCOUNT in key

    actions: list[dict[str, Any]] = []
    clients: dict[str, dict[str, Any]] = {}

    def client(key: str, name: str = "") -> dict[str, Any]:
        if name and key not in names:
            names[key] = name
        return clients.setdefault(key, {
            "key": key, "client": "", "approved": False, "texts_sent": 0, "texts_failed": 0, "fallback": False,
            "calls": 0, "picked_up": False, "not_reached": False, "replies": 0, "promise_date": "",
            "escalated": False, "collected": 0.0,
        })  # fmt: skip

    def act(at: datetime, key: str, what: str) -> None:
        actions.append({"at": at.astimezone(UTC).isoformat(), "key": key, "what": what})

    def inside(at: datetime | None) -> bool:
        return at is not None and start <= at < end

    # Approvals
    approvals = {"batches": 0, "clients": 0, "invoices": 0, "amount": 0.0}
    approved_keys: set[str] = set()
    approved_invoices: dict[str, float] = {}  # invoice number -> balance at its latest approval in the window
    for b in session.scalars(
        select(ApprovalBatch)
        .where(ApprovalBatch.approved_at >= start, ApprovalBatch.approved_at < end)
        .order_by(ApprovalBatch.approved_at)
    ):
        approvals["batches"] += 1
        for c in b.clients or []:
            key = company_key(str(c.get("client_id") or ""))
            if skip(key):
                continue
            row = client(key, str(c.get("client_name") or ""))
            row["approved"] = True
            approved_keys.add(key)
            unticked = {str(x) for x in c.get("excluded") or []}  # left out by Accounting at approval
            for number in unticked:  # a later approval that unticks an invoice takes it back out
                approved_invoices.pop(number, None)
            for inv in c.get("invoices") or []:
                if inv and inv[0] and str(inv[0]) not in unticked:
                    approved_invoices[str(inv[0])] = _money(inv[1])
        act(b.approved_at, "", f"Approval batch by {b.approved_by} ({b.client_count} clients)")
    approvals["clients"] = len(approved_keys)
    approvals["invoices"] = len(approved_invoices)
    approvals["amount"] = round(sum(approved_invoices.values()), 2)

    # Texts and calls (real attempts only)
    queue_key: dict[int, str] = {}

    def qkey(q: ReminderQueue) -> str:
        if q.id not in queue_key:
            key = company_key(q.old_client_id or q.group_key)
            client(key, str((q.invoice_snapshot or {}).get("payer") or ""))
            queue_key[q.id] = key
        return queue_key[q.id]

    texts = {"sent": 0, "failed": 0, "fallback": 0, "delivered": 0, "by_channel": {}}
    calls = {"placed": 0, "picked_up": 0, "not_reached": 0}
    # Manual contacts (Clients -> Contact) are counted apart: they are not the weekly reminders (Prince, 15 Dec).
    manual = {"texts": 0, "calls": 0, "failed": 0, "not_reached": 0}
    rows = session.execute(
        select(ReminderAttempt, ReminderQueue)
        .join(ReminderQueue, ReminderQueue.id == ReminderAttempt.queue_id)
        .where(
            ReminderAttempt.dry_run.is_(False),
            ReminderAttempt.started_at >= start,
            ReminderAttempt.started_at < end,
        )
    ).all()
    for a, q in rows:
        if skip(company_key(q.old_client_id or q.group_key)):
            continue
        key = qkey(q)
        if q.manual:
            who = q.requested_by or "AR"
            if a.channel == "voice" and a.outcome in ("STARTED", "ENDED"):
                manual["calls"] += 1
                act(a.started_at, key, f"Manual call by {who}")
            elif a.channel != "voice" and a.outcome == "SENT":
                manual["texts"] += 1
                act(a.started_at, key, f"Manual {a.channel} by {who}")
            elif a.outcome == "FAILED":
                manual["failed"] += 1
                act(a.started_at, key, f"Manual {a.channel} failed")
            continue
        if a.channel == "voice":
            if a.outcome in ("STARTED", "ENDED"):
                calls["placed"] += 1
                clients[key]["calls"] += 1
                act(a.started_at, key, "Call placed")
            continue
        if a.outcome == "SENT":
            texts["sent"] += 1
            texts["by_channel"][a.channel] = texts["by_channel"].get(a.channel, 0) + 1
            clients[key]["texts_sent"] += 1
            act(a.started_at, key, f"Text sent ({a.channel})")
        elif a.outcome == "FAILED":
            texts["failed"] += 1
            clients[key]["texts_failed"] += 1
            act(a.started_at, key, f"Text failed ({a.channel})")
    events = session.execute(
        select(ReminderEvent, ReminderQueue)
        .join(ReminderQueue, ReminderQueue.id == ReminderEvent.queue_id)
        .where(ReminderEvent.at >= start, ReminderEvent.at < end,
               ReminderEvent.event.in_(("FALLBACK", "DELIVERED", "CALL_CONNECTED", "CALL_NOT_REACHED")))
    ).all()  # fmt: skip
    for e, q in events:
        if skip(company_key(q.old_client_id or q.group_key)):
            continue
        key = qkey(q)
        if q.manual:
            if e.event == "CALL_NOT_REACHED":
                manual["not_reached"] += 1
            continue
        if e.event == "FALLBACK":
            texts["fallback"] += 1
            clients[key]["fallback"] = True
            act(e.at, key, "Fallback channel used")
        elif e.event == "DELIVERED":
            texts["delivered"] += 1
        elif e.event == "CALL_CONNECTED":
            calls["picked_up"] += 1
            clients[key]["picked_up"] = True
            act(e.at, key, "Call picked up")
        else:
            calls["not_reached"] += 1
            clients[key]["not_reached"] = True
            act(e.at, key, "Not reached by phone")

    # Replies, promises, escalations
    replies: dict[str, Any] = {"total": 0, "by_channel": {}}
    for m in session.scalars(select(ClientMessage).where(
        ClientMessage.direction == "in", ClientMessage.source != "try_reply",
        ClientMessage.occurred_at >= start, ClientMessage.occurred_at < end,
    )):  # fmt: skip
        key = company_key(m.client_id)
        if skip(key):
            continue
        client(key)["replies"] += 1
        replies["total"] += 1
        replies["by_channel"][m.channel] = replies["by_channel"].get(m.channel, 0) + 1
        act(m.occurred_at, key, f"Customer replied ({m.channel})")
    promises = 0
    for p in session.scalars(select(Promise).where(
        Promise.status != "cancelled", Promise.created_at >= start, Promise.created_at < end
    )):  # fmt: skip
        key = company_key(p.client_id)
        if skip(key):
            continue
        promises += 1
        client(key)["promise_date"] = p.promise_date.isoformat()
        act(p.created_at, key, f"Promise to pay {p.promise_date.isoformat()} ({p.reason})")
    escalations = {"opened": 0, "resolved": 0}
    for e in session.scalars(select(Escalation)):
        key = company_key(e.client_id)
        if skip(key):
            continue
        if inside(e.created_at):
            escalations["opened"] += 1
            client(key, e.client_name)["escalated"] = True
            act(e.created_at, key, f"Escalated: {e.reason[:120]}")
        if inside(e.resolved_at):
            escalations["resolved"] += 1
            client(key, e.client_name)
            act(e.resolved_at, key, "Escalation resolved")

    # Collected on approved invoices
    collected = {"amount": 0.0, "invoices": 0}
    approved = _approved_invoices(session)
    if approved:
        for inv in session.scalars(select(Invoice).where(Invoice.invoice_number.in_(list(approved)))):
            key, name, then = approved[str(inv.invoice_number)]
            if skip(key):
                continue
            drop = round(then - _money(inv.balance), 2)
            paid = _paid_on(inv)
            if drop > 0 and inside(paid):
                collected["amount"] = round(collected["amount"] + drop, 2)
                collected["invoices"] += 1
                row = client(key, name)
                row["collected"] = round(row["collected"] + drop, 2)
                act(paid, key, f"Payment on {inv.invoice_number}: {drop:,.2f}")  # type: ignore[arg-type]

    for key, row in clients.items():
        row["client"] = names.get(key) or key
        row["test_account"] = TEST_ACCOUNT in row["client"].lower() or TEST_ACCOUNT in key
    for a in actions:
        a["client"] = names.get(a.pop("key"), "") if a.get("key") else ""
    actions.sort(key=lambda a: a["at"])
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "summary": {
            "approvals": approvals,
            "texts": texts,
            "calls": calls,
            "manual": manual,
            "replies": replies,
            "promises": promises,
            "escalations": escalations,
            "collected": collected,
        },  # fmt: skip
        "actions": actions,
        "clients": sorted(clients.values(), key=lambda r: r["client"].lower()),
    }
