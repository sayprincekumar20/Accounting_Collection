"""Builds this cycle's reminder queue: one TEXT row and one CALL row per client (payer x mobile), each with a status.

Approval is per invoice and frozen into the row. A row that has been claimed, sent or locked is never changed again.
Nothing here sends: it only decides and records."""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.cycle import approval_counts, cycle_start
from app.domain.engine_groups import FixItem, Group, InvoiceIn, build_groups
from app.domain.fix_help import help_for
from app.domain.planning import planned_day
from app.domain.sales_team import is_employee_owner, name_key
from app.engine.bounces import bounced_addresses
from app.engine.composer import choose_channel
from app.engine.escalation_pause import REASON, escalated_keys
from app.engine.source import load_inputs
from app.models import (
    Approval,
    CrmAccount,
    EngineCycle,
    Promise,
    ReminderEvent,
    ReminderQueue,
    SalesTeamMember,
    Statement,
)

MIN_BRANCHES = 5
ALL = {"pdf": True, "text": True, "call": True}
REBUILDABLE = {"PENDING", "WAITING_APPROVAL", "WAITING_SCHEDULE", "SUPPRESSED", "SKIPPED", "STALE"}
# One build at a time: the scheduled one and the one made right after an approval. Held until the build commits.
BUILD_LOCK = text("select pg_advisory_xact_lock(hashtext('reminder_queue_build'))")


def _approved(
    g: Group, approvals: dict[str, Approval], start: datetime
) -> list[tuple[InvoiceIn, dict[str, bool]]]:
    out = []
    for i in g.invoices:
        a = approvals.get(i.old_company_key)
        if not (a and a.approved and approval_counts(a.approved_at, start)):
            continue
        if i.number in {str(x) for x in (a.excluded_invoices or [])}:
            continue
        plan = {k: bool(v) for k, v in ((a.invoice_plan or {}).get(i.number) or {}).items() if k in ALL}
        out.append((i, ALL | plan))
    return out


def _statement_for(
    approved: list[tuple[InvoiceIn, dict[str, bool]]], statements: dict[str, Statement]
) -> int | None:
    """The newest statement of one of the group's approved companies."""
    found = [st for i, _ in approved if (st := statements.get(i.old_company_key))]
    return max(found, key=lambda st: st.confirmed_at).id if found else None


def _plan(
    g: Group,
    approved: list[tuple[InvoiceIn, dict[str, bool]]],
    approvals: dict[str, Approval],
    start: datetime,
) -> tuple[date | None, str]:
    """The group's contact day this week, from its latest approval that counts (Prince, 10 Dec)."""
    ats = [a.approved_at for i, _ in approved if (a := approvals.get(i.old_company_key)) and a.approved_at]
    return planned_day(g.collection_schedule, max(ats), start) if ats else (None, "")


def _unlocked(g: Group, approvals: dict[str, Approval], start: datetime) -> bool:
    """Accounting unlocked text and call for this 5+ branch group with an approval of the current cycle."""
    return any(
        (a := approvals.get(i.old_company_key))
        and a.approved
        and a.allow_multibranch
        and approval_counts(a.approved_at, start)
        for i in g.invoices
    )


def _decide(
    g: Group,
    approved: list[tuple[InvoiceIn, dict[str, bool]]],
    members: set[str],
    promises: set[str],
    plan: tuple[date | None, str],
    today: date,
    employee_owners: str = "",
    unlocked: bool = False,
    escalated: frozenset[str] | set[str] = frozenset(),
) -> tuple[str, str, str]:
    """(status, reason_code, reason)"""
    owner = name_key(g.owner)
    if g.internal:
        return "SKIPPED", "INTERNAL", "internal Rare account: never contacted"
    if is_employee_owner(g.owner, employee_owners):
        return "SKIPPED", "EMPLOYEE", "account owned by a Rare employee: never contacted"
    if members and owner and owner not in members:
        return "SKIPPED", "NOT_SALES_TEAM", "account owner is not in the Sales Team"
    if g.jackson:
        return "SKIPPED", "JACKSON_LIM", "sales person JACKSON LIM: never contacted"
    if g.branch_count >= MIN_BRANCHES and not unlocked:
        return "SKIPPED", "PDF_ONLY", f"{g.branch_count} branches: statement PDF only, never contacted"
    if not approved:
        return "WAITING_APPROVAL", "NO_APPROVAL", "no approval for this cycle"
    if promises & {i.old_company_key for i, _ in approved}:
        return "SUPPRESSED", "PROMISE", "an open payment promise pauses reminders"
    if escalated & ({i.old_company_key for i, _ in approved} | {g.payer_name.strip().lower()}):
        return "SUPPRESSED", "ESCALATION", REASON
    day, why = plan
    if day is None:
        return "WAITING_SCHEDULE", "NO_DAY_LEFT", "no sending day left this week (Monday to Friday)"
    if today < day:
        how = "the client's preferred day" if why == "preference" else "Wednesday to Friday"
        return (
            "WAITING_SCHEDULE",
            "NOT_COLLECTION_DAY",
            f"planned for {day.strftime('%A')}, {day.isoformat()} ({how})",
        )
    return "PENDING", "", ""


def _snapshot(
    g: Group,
    approved: list[tuple[InvoiceIn, dict[str, bool]]],
    today: str,
    credit: tuple[float | None, str] = (None, ""),
) -> dict[str, Any]:
    if not approved:
        return {}
    invoices = [
        {
            "number": i.number, "balance": i.balance, "due_date": i.due_date, "rule_due_date": i.rule_due_date,
            "customer_id": i.customer_id, "customer_name": i.customer_name,
            "counter_date": i.counter_date, "credit_terms": i.credit_terms,
            "overdue": bool(i.rule_due_date and i.rule_due_date < today), **flags,
        }
        for i, flags in approved
    ]  # fmt: skip
    return {
        "payer": g.payer_name, "person": g.person, "mobile": g.mobile, "email": g.email,
        "branch_count": g.branch_count, "invoices": invoices,
        "total": round(sum(x["balance"] for x in invoices), 2),
        "overdue_total": round(sum(x["balance"] for x in invoices if x["overdue"]), 2),
        "credit_limit": credit[0], "credit_terms": credit[1],
    }  # fmt: skip


def _desired(
    g: Group,
    approved: list[tuple[InvoiceIn, dict[str, bool]]],
    decision: tuple[str, str, str],
    today: str,
    plan: tuple[date | None, str] = (None, ""),
    statement_id: int | None = None,
    credit: tuple[float | None, str] = (None, ""),
) -> list[dict[str, Any]]:
    status, code, reason = decision
    live = status in ("PENDING", "WAITING_SCHEDULE", "SUPPRESSED")  # approved path
    kinds = []
    if (
        (not live and status != "WAITING_APPROVAL")
        or status == "WAITING_APPROVAL"
        or any(f["text"] for _, f in approved)
    ):
        kinds.append("TEXT")
    if g.mobile and (not live or any(f["call"] for _, f in approved)):
        kinds.append("CALL")
    snap = _snapshot(g, approved, today, credit) if live else {}
    text_channel = choose_channel(g.mobile, g.email, overdue_total=g.overdue_total(today))
    base = {
        "group_key": g.key, "old_client_id": next((i.old_client_id for i in g.invoices if i.old_client_id), None),
        "parent_key": g.payer_name.strip().lower(), "contact_number": g.mobile or None, "contact_email": g.email or None,
        "status": status, "reason_code": code or None, "reason": reason or None,
        "invoice_snapshot": snap, "overdue_total": g.overdue_total(today),
        "planned_day": plan[0] if live else None, "planned_by": (plan[1] or None) if live else None,
        "statement_id": statement_id if live else None,
    }  # fmt: skip
    return [base | {"kind": k, "channel": "voice" if k == "CALL" else text_channel} for k in kinds]


def build_cycle(
    session: Session, settings: Settings, now: datetime, *, shadow: bool, dry_run: bool
) -> dict[str, Any]:
    local = now.astimezone(ZoneInfo("Asia/Manila"))
    today = local.date().isoformat()
    start = cycle_start(now)
    # Taken before anything is read, so a build never writes from approvals that changed meanwhile.
    if not dry_run:
        session.execute(BUILD_LOCK)
    invoices, accounts, contacts = load_inputs(session, settings, today)
    result = build_groups(invoices, accounts, contacts, today)
    bounced = bounced_addresses(session)
    for g in result.groups:  # an address that bounced is not used until it is changed in Zoho
        if g.email and g.email.strip().lower() in bounced:
            result.fix.append(
                FixItem(g.payer_id, g.payer_name, "BOUNCED", f"{g.email}: {bounced[g.email.strip().lower()]}")
            )
            g.email = ""
    approvals = {
        a.company_key: a for a in session.scalars(select(Approval).execution_options(populate_existing=True))
    }
    members = {m.name_key for m in session.scalars(select(SalesTeamMember))}
    promises = {
        p.company_key
        for p in session.scalars(select(Promise).where(Promise.status == "open"))
        if str(p.promise_date) >= today
    }
    escalated = escalated_keys(session, now)
    # The statement PDF Accounting approved goes with the reminders (email, Viber and WhatsApp send it as a file;
    # without one they are blocked). Latest per company, whenever it was made: approving makes a new version dated that
    # day, so the latest is what was approved; an older one is a fallback when approving made none (e.g. statements
    # were switched off). Only clients approved this week get reminders at all (Prince, 14 Dec).
    statements: dict[str, Statement] = {}
    for st in session.scalars(
        select(Statement).where(Statement.source != "manual").order_by(Statement.confirmed_at)
    ):
        statements[st.company_key] = st
    cycle = session.scalar(select(EngineCycle).where(EngineCycle.start_at == start))
    if cycle is None:
        # A cycle opened inside this week under the old Wednesday rule (deployed mid-week) becomes this week's cycle.
        cycle = session.scalar(
            select(EngineCycle)
            .where(EngineCycle.start_at > start, EngineCycle.start_at < start + timedelta(days=7))
            .order_by(EngineCycle.start_at)
            .limit(1)
        )
        if cycle is not None and not dry_run:
            cycle.start_at, cycle.end_at = start, start + timedelta(days=7)
    if cycle is None and not dry_run:
        cycle = EngineCycle(start_at=start, end_at=start + timedelta(days=7), status="open", built_at=now)
        session.add(cycle)
        session.flush()
    existing: dict[tuple[str, str], ReminderQueue] = {}
    if cycle:
        mine = select(ReminderQueue).where(
            ReminderQueue.cycle_id == cycle.id, ReminderQueue.manual.is_(False)
        )
        if (
            not dry_run
        ):  # locked and re-read: a row the sender has just claimed is seen as claimed, and left alone
            mine = mine.order_by(ReminderQueue.id).with_for_update().execution_options(populate_existing=True)
        existing = {(r.group_key, r.kind): r for r in session.scalars(mine)}
    # The payer's credit limit and terms from Zoho CRM, for Grace (Prince, 15 Dec).
    credit = {
        a.zoho_id: (float(a.credit_limit) if a.credit_limit is not None else None, a.credit_terms or "")
        for a in session.scalars(
            select(CrmAccount).where(CrmAccount.zoho_id.in_({g.payer_id for g in result.groups}))
        )
    }
    created = updated = frozen = 0
    by_status: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for rank, g in enumerate(result.groups):
        approved = _approved(g, approvals, start)
        plan = _plan(g, approved, approvals, start)
        for want in _desired(
            g,
            approved,
            _decide(
                g,
                approved,
                members,
                promises,
                plan,
                local.date(),
                settings.employee_owners,
                _unlocked(g, approvals, start),
                escalated,
            ),
            today,
            plan,
            _statement_for(approved, statements),
            credit.get(g.payer_id, (None, "")),
        ):
            key = (want["group_key"], want["kind"])
            seen.add(key)
            row = existing.get(key)
            if row is None:
                created += 1
                by_status[want["status"]] = by_status.get(want["status"], 0) + 1
                if not dry_run and cycle:
                    row = ReminderQueue(cycle_id=cycle.id, priority=rank, shadow=shadow, **want)
                    session.add(row)
                    session.flush()
                    session.add(
                        ReminderEvent(
                            queue_id=row.id,
                            event="QUEUED",
                            reason_code=want["status"],
                            detail={"reason": want["reason"]},
                        )
                    )
                continue
            by_status[row.status] = by_status.get(row.status, 0) + 1
            if (
                row.attempts
                or row.claimed_at
                or row.sent_at
                or row.locked_at
                or row.status not in REBUILDABLE
            ):
                frozen += 1
                continue
            changes = {k: v for k, v in want.items() if getattr(row, k) != v}
            if (
                row.shadow != shadow
            ):  # an unsent row follows the mode: shadow rows become real in core (and back)
                changes["shadow"] = shadow
            if not changes:
                continue
            updated += 1
            by_status[row.status] -= 1
            by_status[want["status"]] = by_status.get(want["status"], 0) + 1
            if not dry_run:
                if "status" in changes:
                    session.add(
                        ReminderEvent(
                            queue_id=row.id,
                            event="STATUS_CHANGED",
                            reason_code=want["status"],
                            detail={"from": row.status, "to": want["status"]},
                        )
                    )
                for k, v in changes.items():
                    setattr(row, k, v)
    for key, row in existing.items():
        if (
            key not in seen
            and row.status in REBUILDABLE
            and row.status != "STALE"
            and not row.attempts
            and not dry_run
        ):
            session.add(
                ReminderEvent(
                    queue_id=row.id,
                    event="STATUS_CHANGED",
                    reason_code="STALE",
                    detail={"from": row.status, "to": "STALE"},
                )
            )
            row.status, row.reason_code, row.reason = "STALE", "GROUP_GONE", "no longer in the open invoices"
    if not dry_run:
        session.commit()
    companies: dict[str, list[str]] = {}
    for g in result.groups:
        for company in {i.old_company_key for i in g.invoices}:
            companies.setdefault(company, []).append(g.key)
    return {
        "dry_run": dry_run, "cycle_id": cycle.id if cycle else None, "groups": len(result.groups),
        "rows_created": created, "rows_updated": updated, "frozen": frozen,
        "by_status": {k: v for k, v in by_status.items() if v},
        "companies": companies,  # which queue groups hold each company's invoices (approvals are per company)
        "fix": [
            {"payer_id": f.payer_id, "payer_name": f.payer_name, "code": f.code, "detail": f.detail,
             "chain": f.chain, "label": help_for(f.code)[0], "how_to_fix": help_for(f.code)[1]}
            for f in result.fix
        ],
    }  # fmt: skip
