"""Grace's call queue: place calls inside the windows, handle the end-of-call report, schedule the second call, report the
clients nobody could reach, and the 'Call again' action for AR.

Same safety shape as the text path: shadow rows use a dry-run caller and reach nobody; a real call needs engine.guard to pass,
a slot under the daily voice limit, and happens at most twice per client per cycle on its own (a person can add more with
'Call again'). The text goes first: a client is called only when its text is no longer waiting."""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.engine.escalation_pause import REASON as ESCALATION_REASON
from app.engine.escalation_pause import is_escalated
from app.engine.guard import SendBlocked, check_send
from app.engine.limits import claim_for_send
from app.engine.voice_payload import build_variable_values, vapi_number
from app.engine.voice_rules import can_place, is_retryable, second_call_slot
from app.models import FeatureSwitch, Promise, ReminderAttempt, ReminderEvent, ReminderQueue
from app.outbound import OutboundDisabled, ensure_allowed
from app.senders.vapi import start_call

log = logging.getLogger("engine.voice")
WAITING_TEXT = (
    "PENDING",
    "PROCESSING",
    "WAITING_APPROVAL",
    "WAITING_QUOTA",
    "WAITING_SCHEDULE",
)  # as n8n 03_Voice_Pump
MAX_PER_RUN = 2


@dataclass
class CallResult:
    outcome: str  # STARTED | FAILED | BLOCKED
    provider: str
    call_id: str | None = None
    error_code: str | None = None
    error_text: str | None = None


class Caller(Protocol):
    def place(
        self,
        *,
        to: str,
        client_id: str,
        client_name: str,
        person: str,
        amount: float,
        invoices: list[str],
        ref: str,
        variables: dict[str, Any],
    ) -> CallResult: ...


class DryRunCaller:
    def place(self, *, ref: str, **_: Any) -> CallResult:
        return CallResult("STARTED", "dryrun", call_id=f"dry-call-{ref}")


class ProviderCaller:
    """Places the call through Vapi. It acts only when the outbound lock is open and the key, assistant and number are set."""

    def __init__(self, settings: Settings | None = None, http: Any = None) -> None:
        from app.config import get_settings

        self.settings = settings or get_settings()
        self.http = http

    def can_call(self) -> bool:
        s = self.settings
        return bool(s.vapi_api_key and s.vapi_assistant_id and s.vapi_phone_number_id)

    def place(
        self, *, to: str, client_name: str = "", variables: dict[str, Any] | None = None, **_: Any
    ) -> CallResult:
        try:
            ensure_allowed("voice", self.settings)
        except OutboundDisabled:
            return CallResult("BLOCKED", "vapi", error_code="OUTBOUND_LOCKED")
        if not self.can_call():
            return CallResult("BLOCKED", "vapi", error_code="NO_VOICE_PROVIDER")
        try:
            number = vapi_number(to)
        except ValueError:
            return CallResult(
                "FAILED", "vapi", error_code="BAD_NUMBER", error_text="not a Philippine mobile number"
            )
        try:
            call_id = start_call(
                self.settings, number=number, name=client_name, variables=variables or {}, http=self.http
            )["call_id"]
        except httpx.HTTPStatusError as exc:
            return CallResult(
                "FAILED",
                "vapi",
                error_code=f"VAPI_{exc.response.status_code}",
                error_text="Vapi refused the call",
            )
        except httpx.HTTPError as exc:
            return CallResult("FAILED", "vapi", error_code="VAPI_UNREACHABLE", error_text=type(exc).__name__)
        if not call_id:
            return CallResult(
                "FAILED", "vapi", error_code="NO_CALL_ID", error_text="Vapi returned no call id"
            )
        return CallResult("STARTED", "vapi", call_id=call_id)


def _event(
    session: Session,
    row: ReminderQueue,
    event: str,
    code: str | None = None,
    actor: str = "engine",
    **detail: Any,
) -> None:
    session.add(ReminderEvent(queue_id=row.id, event=event, reason_code=code, detail=detail, actor=actor))


def _voice_attempts(session: Session, row: ReminderQueue) -> list[ReminderAttempt]:
    return list(
        session.scalars(
            select(ReminderAttempt)
            .where(ReminderAttempt.queue_id == row.id, ReminderAttempt.channel == "voice")
            .order_by(ReminderAttempt.id)
        )
    )


def _unreached(session: Session, row: ReminderQueue, now: datetime, why: str) -> str:
    """The call did not reach the client: one more try if the cycle still has room, else report it to AR."""
    if row.manual:  # a manual call is never retried by itself (Prince, 15 Dec)
        row.status, row.reason_code, row.claimed_at = "CALL_NOT_REACHED", "MANUAL_NOT_REACHED", None
        row.reason = "Grace could not reach the client on AR's manual call"
        _event(session, row, "CALL_NOT_REACHED", "MANUAL_NOT_REACHED", last=why[:60])
        session.commit()
        return "NOT_REACHED"
    n = len(_voice_attempts(session, row))
    slot = second_call_slot(now) if n < 2 else None
    if slot is not None:
        row.status, row.scheduled_for, row.claimed_at = "PENDING", slot, None
        _event(session, row, "CALL_RETRY_SCHEDULED", why[:40], at=slot.isoformat())
        session.commit()
        return "RETRY_SCHEDULED"
    code = "SECOND_CALL_UNANSWERED" if n >= 2 else "NO_TIME_LEFT"
    row.status, row.reason_code, row.claimed_at = "CALL_NOT_REACHED", code, None
    row.reason = "Grace could not reach the client: AR to call again or call by hand"
    _event(session, row, "CALL_NOT_REACHED", code, last=why[:60])
    session.commit()
    return "NOT_REACHED"


def _promise_active(session: Session, row: ReminderQueue, today: date) -> bool:
    key = (row.parent_key or "").strip().lower()
    if not key:
        return False
    return any(
        p.promise_date >= today
        for p in session.scalars(select(Promise).where(Promise.company_key == key, Promise.status == "open"))
    )


def _start(session: Session, row: ReminderQueue, now: datetime, caller: Caller, actor: str = "engine") -> str:
    """Places the call for a row that holds a slot. STARTED, MISSED (could not start) or BLOCKED."""
    snap = row.invoice_snapshot or {}
    tries = len(_voice_attempts(session, row))
    client_id = row.old_client_id or row.group_key
    source = "MANUAL" if actor != "engine" else "RETRY" if tries else "WEEKLY_AUTO"
    variables = build_variable_values(
        snap, client_id=client_id, today=now.astimezone(ZoneInfo("Asia/Manila")).date(),
        trigger_source=source, requested_by=actor if actor != "engine" else "",
    )  # fmt: skip
    res = caller.place(
        to=row.contact_number or "", client_id=client_id, client_name=str(snap.get("payer") or ""),
        person=str(snap.get("person") or ""), amount=float(snap.get("total") or 0),
        invoices=[str(i.get("number")) for i in snap.get("invoices", [])], ref=f"{row.id}-{tries + 1}",
        variables=variables,
    )  # fmt: skip
    if res.outcome == "BLOCKED":
        if row.manual:
            row.status, row.reason_code, row.reason = "FAILED", res.error_code, (res.error_text or "")[:300]
        else:
            row.status, row.claimed_at = "PENDING", None
        _event(session, row, "BLOCKED", res.error_code, actor)
        session.commit()
        return "BLOCKED"
    session.add(
        ReminderAttempt(
            queue_id=row.id, channel="voice", provider=res.provider, started_at=now, finished_at=now,
            outcome="STARTED" if res.outcome == "STARTED" else "FAILED", provider_message_id=res.call_id,
            error_code=res.error_code, error_text=res.error_text, dry_run=res.provider == "dryrun",
        )
    )  # fmt: skip
    row.attempts = (row.attempts or 0) + 1
    if res.outcome == "STARTED":
        row.status, row.sent_at = "CALLING", now
        _event(session, row, "CALL_STARTED", None, actor, call_id=res.call_id)
        session.commit()
        return "STARTED"
    _event(session, row, "CALL_START_FAILED", res.error_code, actor)
    _unreached(session, row, now, res.error_code or "START_FAILED")
    return "MISSED"


def place_calls(
    session: Session,
    settings: Settings,
    now: datetime,
    *,
    real_caller: Caller | None,
    max_calls: int = MAX_PER_RUN,
) -> dict[str, Any]:
    out: dict[str, Any] = {"placed": 0, "blocked": None, "waiting_quota": 0}
    local = now.astimezone(ZoneInfo("Asia/Manila"))
    day, today = local.date(), local.date()
    rows = session.scalars(
        select(ReminderQueue)
        .where(
            ReminderQueue.kind == "CALL", ReminderQueue.status == "PENDING", ReminderQueue.manual.is_(False),
            (ReminderQueue.scheduled_for.is_(None)) | (ReminderQueue.scheduled_for <= now),
        )
        .order_by(ReminderQueue.priority, ReminderQueue.id)
    ).all()  # fmt: skip
    for row in rows:
        if out["placed"] >= max_calls:
            break
        if not can_place(now, len(_voice_attempts(session, row)) + 1):
            continue
        text = session.scalar(
            select(ReminderQueue.status).where(
                ReminderQueue.cycle_id == row.cycle_id,
                ReminderQueue.group_key == row.group_key,
                ReminderQueue.kind == "TEXT",
                ReminderQueue.manual.is_(False),
            )
        )
        if text in WAITING_TEXT:
            continue
        if _promise_active(session, row, today):
            row.status, row.reason_code, row.reason = (
                "SUPPRESSED",
                "PROMISE",
                "an open payment promise pauses calls",
            )
            _event(session, row, "STATUS_CHANGED", "PROMISE")
            session.commit()
            continue
        if is_escalated(session, now, parent_key=row.parent_key, client_id=row.old_client_id):
            row.status, row.reason_code, row.reason = "SUPPRESSED", "ESCALATION", ESCALATION_REASON
            _event(session, row, "STATUS_CHANGED", "ESCALATION")
            session.commit()
            continue
        caller: Caller | None = DryRunCaller() if row.shadow else real_caller
        if not row.shadow:
            try:
                check_send(session, "voice", settings)
            except SendBlocked as exc:
                _event(session, row, "BLOCKED", exc.code)
                session.commit()
                out["blocked"] = out["blocked"] or exc.code
                continue
            if caller is None or not getattr(caller, "can_call", lambda: True)():
                _event(session, row, "BLOCKED", "NO_VOICE_PROVIDER")
                session.commit()
                out["blocked"] = out["blocked"] or "NO_VOICE_PROVIDER"
                continue
        if not claim_for_send(session, row, settings, day):
            out["waiting_quota"] += row.status == "WAITING_QUOTA"
            continue
        assert caller is not None
        if _start(session, row, now, caller) == "STARTED":
            out["placed"] += 1
    return out


def apply_call_report(
    session: Session, settings: Settings, *, call_id: str, ended_reason: str, transcript: str, now: datetime
) -> str:
    """The provider's end-of-call report, already reduced to what the engine needs."""
    att = session.scalar(
        select(ReminderAttempt).where(
            ReminderAttempt.provider_message_id == call_id, ReminderAttempt.channel == "voice"
        )
    )
    if att is None:
        return "UNKNOWN_CALL"
    row = session.get(ReminderQueue, att.queue_id)
    assert row is not None
    if row.status != "CALLING":
        return "DUPLICATE" if att.outcome == "ENDED" else "IGNORED"
    att.outcome, att.error_code = "ENDED", ended_reason[:60]
    if is_retryable(ended_reason, transcript):
        return _unreached(session, row, now, ended_reason)
    row.status, row.locked_at = "LOCKED", now
    _event(session, row, "CALL_CONNECTED", None, ended=ended_reason)
    session.commit()
    return "CONNECTED"


def call_again(
    session: Session,
    settings: Settings,
    row_id: int,
    *,
    actor: str,
    now: datetime,
    real_caller: Caller | None,
) -> str:
    """AR's 'Call again': one call now, for a client Grace could not reach. Still bound by the lock, the kill switch and the limit."""
    row = session.get(ReminderQueue, row_id)
    if row is None or row.kind != "CALL":
        return "NOT_FOUND"
    if row.status != "CALL_NOT_REACHED":
        return "REFUSED"
    local = now.astimezone(ZoneInfo("Asia/Manila"))
    if _promise_active(session, row, local.date()):
        _event(session, row, "BLOCKED", "PROMISE", actor)
        session.commit()
        return "BLOCKED"
    caller: Caller | None = DryRunCaller() if row.shadow else real_caller
    if not row.shadow:
        try:
            check_send(session, "voice", settings)
        except SendBlocked as exc:
            _event(session, row, "BLOCKED", exc.code, actor)
            session.commit()
            return "BLOCKED"
        if caller is None or not getattr(caller, "can_call", lambda: True)():
            _event(session, row, "BLOCKED", "NO_VOICE_PROVIDER", actor)
            session.commit()
            return "BLOCKED"
    _event(session, row, "CALL_AGAIN", None, actor)
    row.status, row.reason_code, row.reason = "PENDING", None, None
    session.commit()
    if not claim_for_send(session, row, settings, local.date()):
        if row.status != "WAITING_QUOTA":  # another run took the row in between: leave it to that run
            return "BLOCKED"
        row.status, row.reason_code = "CALL_NOT_REACHED", "DAILY_LIMIT"
        session.commit()
        return "WAITING_QUOTA"
    assert caller is not None
    return _start(session, row, now, caller, actor)


def voice_pump_job(session: Session) -> dict[str, Any]:
    from app.config import get_settings

    switch = session.get(FeatureSwitch, "wave4.reminders")
    mode = switch.mode if switch else "missing"
    if mode not in ("shadow", "core"):
        return {"skipped": f"mode {mode}"}
    return place_calls(
        session,
        get_settings(),
        datetime.now(UTC),
        real_caller=ProviderCaller(get_settings()) if mode == "core" else None,
    )
