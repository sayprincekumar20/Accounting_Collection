"""Phase 1 schema: foundation tables only.

The business tables (clients, invoices, approvals, conversations, sends...) are added wave by wave. Until then the
data of the n8n tables is landed as-is in `n8n_rows` (one JSON document per row), so it can be compared with n8n
before anything depends on it.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AuditLog(Base):
    """Who did what and when: every approval, PDF confirmation, send and switch change is recorded here."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(80), index=True)
    subject_type: Mapped[str | None] = mapped_column(String(40))
    subject_id: Mapped[str | None] = mapped_column(String(200))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(64))


class FeatureSwitch(Base):
    """One switch per piece being moved off n8n. mode: n8n (old path), shadow (runs, writes nothing live), core."""

    __tablename__ = "feature_switches"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    mode: Mapped[str] = mapped_column(String(10), default="n8n")
    note: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str] = mapped_column(String(80), default="system")


class ImportRun(Base):
    __tablename__ = "import_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="running")
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class N8nRow(Base):
    """A row of an n8n data table, landed unchanged (read-only copy)."""

    __tablename__ = "n8n_rows"

    table_name: Mapped[str] = mapped_column(String(60), primary_key=True)
    row_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Approval(Base):
    """The accounting team's approval of a company for the current cycle (latest approval per company only).
    The history of every change is in audit_log."""

    __tablename__ = "approvals"

    company_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(250))
    client_name: Mapped[str] = mapped_column(String(200), default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str] = mapped_column(String(80))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(String(500), default="")
    allow_multibranch: Mapped[bool] = mapped_column(Boolean, default=False)
    # Invoice numbers unticked at approval: not sent this cycle.
    excluded_invoices: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # What Accounting decided per invoice: {invoice_number: {"pdf": bool, "text": bool, "call": bool}}.
    # An invoice that is not listed gets the default (all three). 5+ branch accounts are always PDF only.
    invoice_plan: Mapped[dict[str, dict[str, bool]]] = mapped_column(JSONB, default=dict)


class ApprovalHistory(Base):
    """Every approval action, per company and weekly cycle, with the invoices at that moment. The agents answer a
    client's own message from this when the current cycle has no approval (nothing is ever deleted)."""

    __tablename__ = "approval_history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_key: Mapped[str] = mapped_column(String(200), index=True)
    client_id: Mapped[str] = mapped_column(String(250))
    client_name: Mapped[str] = mapped_column(String(200), default="")
    cycle_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    approved: Mapped[bool] = mapped_column(Boolean)
    approved_by: Mapped[str] = mapped_column(String(80))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    excluded_invoices: Mapped[list[str]] = mapped_column(JSONB, default=list)
    invoice_plan: Mapped[dict[str, dict[str, bool]]] = mapped_column(JSONB, default=dict)
    invoices: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    note: Mapped[str] = mapped_column(String(500), default="")
    source: Mapped[str] = mapped_column(String(40), default="dashboard")


class ApprovalBatch(Base):
    """One approval action = one batch: the clients approved in that request, with their balance at that moment."""

    __tablename__ = "approval_batches"

    batch_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str] = mapped_column(String(80))
    source: Mapped[str] = mapped_column(String(40), default="dashboard")
    client_count: Mapped[int] = mapped_column(Integer)
    balance_at_approval: Mapped[float] = mapped_column(Numeric(14, 2))
    overdue_at_approval: Mapped[float] = mapped_column(Numeric(14, 2))
    clients: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    note: Mapped[str] = mapped_column(String(500), default="")


class WeeklyRemark(Base):
    """The remarks an invoice carried in one weekly AR report (week = its Monday), read next week as "remarks from last
    week". Replaces n8n's weekly_remarks table."""

    __tablename__ = "weekly_remarks"
    __table_args__ = (UniqueConstraint("client_id", "invoice_number", "week", name="uq_weekly_remarks"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    invoice_number: Mapped[str] = mapped_column(String(60))
    week: Mapped[Any] = mapped_column(Date, index=True)
    remarks: Mapped[str] = mapped_column(String(500), default="")


class IssueEvent(Base):
    """History of an escalation or a system notification: the AI's diagnosis, actions, status changes and the
    final resolution, with who and when (replaces n8n's issue_log table)."""

    __tablename__ = "issue_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    issue_id: Mapped[str] = mapped_column(String(200), index=True)
    issue_kind: Mapped[str] = mapped_column(String(12))
    ref: Mapped[str] = mapped_column(String(80), default="")
    event: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(String(1000))
    detail: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(80), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DashboardLog(Base):
    """The assistant's audit log and the browser error reports (replaces n8n's assistant_audit_log table)."""

    __tablename__ = "dashboard_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    timestamp_text: Mapped[str] = mapped_column(String(40), default="")
    user_name: Mapped[str] = mapped_column(String(80), default="")
    session_id: Mapped[str] = mapped_column(String(80), default="")
    page: Mapped[str] = mapped_column(String(200), default="")
    action_id: Mapped[str] = mapped_column(String(60), default="", index=True)
    kind: Mapped[str] = mapped_column(String(30), default="")
    args: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="")
    result_summary: Mapped[str] = mapped_column(String(500), default="")


class Statement(Base):
    """A statement PDF the accounting team confirmed. Every version is kept (messages already sent point to them)."""

    __tablename__ = "statements"
    __table_args__ = (UniqueConstraint("client_id", "version", name="uq_statements_client_version"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    company_key: Mapped[str] = mapped_column(String(200))
    client_name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    file_key: Mapped[str] = mapped_column(String(300))
    size_bytes: Mapped[int] = mapped_column(Integer)
    invoice_numbers: Mapped[list[str]] = mapped_column(JSONB, default=list)
    overdue: Mapped[str] = mapped_column(String(30))
    current: Mapped[str] = mapped_column(String(30))
    total: Mapped[str] = mapped_column(String(30))
    as_of: Mapped[str] = mapped_column(String(10))
    confirmed_by: Mapped[str] = mapped_column(String(80))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # "confirm" = checked in the preview dialog; "approval" = made automatically when Accounting approved the client.
    source: Mapped[str] = mapped_column(String(20), default="confirm", server_default="confirm")
    # The copy in Google Drive ("" until it is uploaded, or when Drive is not set up).
    drive_file_id: Mapped[str] = mapped_column(String(100), default="", server_default="")


class CrmAccount(Base):
    """Read-only copy of the Zoho CRM Accounts fields the dashboard filters on (Channel, Sub Channel, Customer Status,
    Account Level). Zoho stays the source; nothing is ever written back to it."""

    __tablename__ = "crm_accounts"

    zoho_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    name_key: Mapped[str] = mapped_column(String(300), index=True)
    customer_status: Mapped[str | None] = mapped_column(String(40))
    channel: Mapped[str | None] = mapped_column(String(120))
    sub_channel: Mapped[str | None] = mapped_column(String(200))
    account_level: Mapped[str | None] = mapped_column(String(40))
    bill_to_parent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    parent_account: Mapped[str | None] = mapped_column(String(300))
    parent_account_id: Mapped[str | None] = mapped_column(String(40))
    collection_schedule: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    modified_time: Mapped[str | None] = mapped_column(String(40))
    credit_terms: Mapped[str | None] = mapped_column(Text)
    credit_limit: Mapped[float | None] = mapped_column(Numeric(20, 2))
    industry: Mapped[str | None] = mapped_column(Text)
    owner_name: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SalesTeamMember(Base):
    """CRM users who belong to the 'Sales Team' group. A client whose Account Owner is not in this list is never
    contacted (it goes to 'Other accounts'). Read-only copy of Zoho."""

    __tablename__ = "sales_team_members"

    name_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    full_name: Mapped[str] = mapped_column(Text)
    user_id: Mapped[str] = mapped_column(String(40))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CrmContact(Base):
    """Read-only copy of the Zoho CRM Contacts (the people the dashboard contacts). Never written back."""

    __tablename__ = "crm_contacts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    account_id: Mapped[str | None] = mapped_column(String(40), index=True)
    full_name: Mapped[str | None] = mapped_column(Text)
    mobile: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    contact_of: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    modified_time: Mapped[str | None] = mapped_column(String(40))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InventoryCustomer(Base):
    """What Zoho Inventory knows about a customer: its link to CRM (contact and account) and payment terms."""

    __tablename__ = "inventory_customers"

    customer_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    contact_name: Mapped[str | None] = mapped_column(Text)
    zcrm_contact_id: Mapped[str | None] = mapped_column(String(40))
    zcrm_account_id: Mapped[str | None] = mapped_column(String(40))
    payment_terms: Mapped[int | None] = mapped_column(Integer)
    payment_terms_label: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    mobile: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ZohoEvent(Base):
    """Every webhook Zoho sent, kept as received (audit and replay). Nothing here is ever sent back to Zoho."""

    __tablename__ = "zoho_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    source: Mapped[str] = mapped_column(String(20))  # inventory | crm
    kind: Mapped[str] = mapped_column(String(30))  # invoice | account | payment | creditnote | unknown
    action: Mapped[str] = mapped_column(String(20))  # upsert | delete | refresh
    record_id: Mapped[str | None] = mapped_column(String(60), index=True)
    applied: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(String(200))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Invoice(Base):
    """Live copy of a Zoho Inventory invoice, kept current by webhooks (and the safety poll)."""

    __tablename__ = "invoices"

    invoice_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    invoice_number: Mapped[str | None] = mapped_column(String(60), index=True)
    customer_id: Mapped[str | None] = mapped_column(String(40), index=True)
    customer_name: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str | None] = mapped_column(String(30))
    invoice_date: Mapped[str | None] = mapped_column(String(10))
    due_date: Mapped[str | None] = mapped_column(String(10))
    total: Mapped[float | None] = mapped_column(Numeric(14, 2))
    balance: Mapped[float | None] = mapped_column(Numeric(14, 2))
    currency_code: Mapped[str | None] = mapped_column(String(8))
    salesperson_name: Mapped[str | None] = mapped_column(String(120))
    last_modified: Mapped[str | None] = mapped_column(String(40))
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ClientMessage(Base):
    """Every message to or from a client, on any channel. The agents read the latest ones as context."""

    __tablename__ = "client_messages"
    __table_args__ = (
        UniqueConstraint("channel", "external_id", name="uq_client_messages_channel_external"),
        CheckConstraint("direction in ('in','out')", name="ck_client_messages_direction"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    company_key: Mapped[str] = mapped_column(String(200), index=True)
    channel: Mapped[str] = mapped_column(String(30))
    direction: Mapped[str] = mapped_column(String(3))
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    cycle_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    invoice_numbers: Mapped[list[str]] = mapped_column(JSONB, default=list)
    thread_id: Mapped[str] = mapped_column(String(200), default="", server_default="", index=True)
    source: Mapped[str] = mapped_column(String(40), default="live")
    # client / reminder / ai / ar / grace / system; empty on older rows (worked out by app.domain.timeline.author_of)
    author: Mapped[str | None] = mapped_column(String(12), nullable=True)
    sent_by: Mapped[str] = mapped_column(String(80), default="", server_default="")
    # what the provider reported for a message we sent: "" (no report yet), delivered or failed (+ the provider's code)
    delivery_status: Mapped[str] = mapped_column(String(20), default="", server_default="")
    delivery_error: Mapped[str] = mapped_column(String(200), default="", server_default="")


class Promise(Base):
    """A client's payment promise or a pause on reminders. Never overwritten: each promise is a row."""

    __tablename__ = "promises"
    __table_args__ = (
        CheckConstraint("status in ('open','kept','broken','cancelled')", name="ck_promises_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    company_key: Mapped[str] = mapped_column(String(200), index=True)
    promise_date: Mapped[Any] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(60))
    channel: Mapped[str] = mapped_column(String(30), default="")
    status: Mapped[str] = mapped_column(String(12), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Escalation(Base):
    """A case that needs a person. Shown in the dashboard; nothing is posted to Cliq."""

    __tablename__ = "escalations"
    __table_args__ = (
        CheckConstraint(
            "status in ('open','in_progress','waiting_customer','resolved')", name="ck_escalations_status"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ref: Mapped[str] = mapped_column(String(120), unique=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    company_key: Mapped[str] = mapped_column(String(200), index=True)
    client_name: Mapped[str] = mapped_column(String(200), default="")
    channel: Mapped[str] = mapped_column(String(30), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")
    assigned_to: Mapped[str] = mapped_column(String(120), default="")
    resolved_by: Mapped[str] = mapped_column(String(120), default="", server_default="")
    ar_note: Mapped[str] = mapped_column(String(500), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClientNote(Base):
    """Short rolling summary per client, rebuilt from stored facts when a newer message exists."""

    __tablename__ = "client_notes"

    client_id: Mapped[str] = mapped_column(String(250), primary_key=True)
    note: Mapped[str] = mapped_column(String(1200), default="")
    generated_from_message_id: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClientFlag(Base):
    """A note the agent leaves on a client (wrong recipient, business closed, contact change request)."""

    __tablename__ = "client_flags"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    note: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReplyDraft(Base):
    """What the reply agent would say to a client's message. Never sent by the backend while the outbound lock is on;
    Accounting reads it in the dashboard (approve / reject)."""

    __tablename__ = "reply_drafts"
    __table_args__ = (
        CheckConstraint(
            "status in ('draft','approved','rejected','sent','suppressed')", name="ck_reply_drafts_status"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(250), index=True)
    company_key: Mapped[str] = mapped_column(String(200), index=True)
    channel: Mapped[str] = mapped_column(String(30))
    inbound_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reply_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="draft")
    summary: Mapped[str] = mapped_column(String(500), default="")
    notified_ar: Mapped[bool] = mapped_column(Boolean, default=False)
    promise_recorded: Mapped[bool] = mapped_column(Boolean, default=False)
    guard_notes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    tool_log: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    model: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_by: Mapped[str] = mapped_column(String(80), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Where the answer goes (the number or address the client wrote from) and the outcome of sending it.
    reply_to: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    send_error: Mapped[str] = mapped_column(String(300), default="", server_default="")


# ---------------------------------------------------------------------------------------------------------------
# Reminder engine (design: docs/superpowers/specs/2026-12-07-reminder-engine-design.md). Additive tables only.
# ---------------------------------------------------------------------------------------------------------------


class EngineControl(Base):
    """Runtime controls: kill_all, kill_voice and pause.<channel>, each {"on": bool}. Read by engine.guard (fail closed)."""

    __tablename__ = "engine_controls"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_by: Mapped[str] = mapped_column(String(80), default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class EngineCounter(Base):
    """Sends per channel per Manila day. Real and shadow are counted apart so a comparison never uses up the real limit."""

    __tablename__ = "engine_counters"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    channel: Mapped[str] = mapped_column(String(20), primary_key=True)
    shadow: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class EngineSchedule(Base):
    """When a job runs: Manila days (0=Monday), a daily window and how often inside it."""

    __tablename__ = "engine_schedule"

    job: Mapped[str] = mapped_column(String(60), primary_key=True)
    days: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    start_time: Mapped[str] = mapped_column(String(5), default="00:00")
    end_time: Mapped[str] = mapped_column(String(5), default="23:59")
    every_minutes: Mapped[int] = mapped_column(Integer, default=60)
    tz: Mapped[str] = mapped_column(String(40), default="Asia/Manila")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class EngineRun(Base):
    """One run of a scheduled job (also what the health monitor reads)."""

    __tablename__ = "engine_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job: Mapped[str] = mapped_column(String(60), index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    counters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(String(500))


class EngineCycle(Base):
    """One weekly cycle (Wednesday 00:00 to the next Wednesday 00:00 Manila)."""

    __tablename__ = "engine_cycles"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="open")
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReminderQueue(Base):
    """One reminder to one client for one cycle. kind TEXT or CALL: at most one of each per client per cycle."""

    __tablename__ = "reminder_queue"
    # One automation TEXT and CALL per client per cycle; manual contacts (AR, from Clients) are not limited.
    __table_args__ = (
        Index(
            "uq_reminder_cycle_group_kind", "cycle_id", "group_key", "kind", unique=True,
            postgresql_where=text("manual = false"),
        ),
    )  # fmt: skip

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    cycle_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("engine_cycles.id"), index=True)
    group_key: Mapped[str] = mapped_column(String(300))
    old_client_id: Mapped[str | None] = mapped_column(String(300))
    parent_key: Mapped[str | None] = mapped_column(String(300))
    contact_number: Mapped[str | None] = mapped_column(String(30))
    contact_email: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(24), index=True)
    reason_code: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(String(300))
    approval_id: Mapped[int | None] = mapped_column(BigInteger)
    invoice_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    statement_id: Mapped[int | None] = mapped_column(BigInteger)
    overdue_total: Mapped[float | None] = mapped_column(Numeric(20, 2))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The day this client is to be texted and called this week, and why ("preference" = its Collection Schedule,
    # "default" = Wednesday to Friday, "no_day_left"). Prince, 10 Dec 2026.
    planned_day: Mapped[Any] = mapped_column(Date, nullable=True)
    planned_by: Mapped[str | None] = mapped_column(String(20), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shadow: Mapped[bool] = mapped_column(Boolean, default=False)
    # AR texted or called the client by hand from Clients -> Contact: never counted, retried or rebuilt by the engine.
    manual: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    requested_by: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ReminderAttempt(Base):
    """Every try to deliver a reminder (real or dry run) with the exact text and the outcome."""

    __tablename__ = "reminder_attempts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    queue_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("reminder_queue.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20))
    provider: Mapped[str] = mapped_column(String(30))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(12))
    provider_message_id: Mapped[str | None] = mapped_column(String(120))
    http_status: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_text: Mapped[str | None] = mapped_column(String(500))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_text: Mapped[str | None] = mapped_column(Text)
    message_hash: Mapped[str | None] = mapped_column(String(64))
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)


class ReminderEvent(Base):
    """Append-only timeline of a reminder: what happened and why (the log the dashboard shows)."""

    __tablename__ = "reminder_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    queue_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("reminder_queue.id"), index=True)
    event: Mapped[str] = mapped_column(String(40), index=True)
    reason_code: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    actor: Mapped[str] = mapped_column(String(80), default="engine")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class EngineAlert(Base):
    """A problem or a to-do for a person, shown on the dashboard only (nothing is posted to Cliq, email or SMS).
    One row per key: it counts occurrences, resolves itself when its cause is gone and reopens if the cause returns."""

    __tablename__ = "engine_alerts"
    __table_args__ = (
        CheckConstraint("severity in ('info','warning','urgent')", name="ck_engine_alerts_severity"),
        CheckConstraint("status in ('open','resolved')", name="ck_engine_alerts_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    severity: Mapped[str] = mapped_column(String(10))
    category: Mapped[str] = mapped_column(String(30), index=True)
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text, default="")
    affected: Mapped[str] = mapped_column(String(300), default="")
    suggested_fix: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(String(80))
    occurrences: Mapped[int] = mapped_column(Integer, default=1)


class EmailBounce(Base):
    """A delivery-failure notice read from the accounting mailbox. Recorded once per Gmail message."""

    __tablename__ = "email_bounces"

    message_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    address: Mapped[str] = mapped_column(String(200), index=True)
    reason_code: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(200), default="")
    subject: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(String(400), default="")
    contact_id: Mapped[str | None] = mapped_column(String(40))
    account_id: Mapped[str | None] = mapped_column(String(40))
    bounced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CallbackLog(Base):
    """Who called back Grace's AR number, how often, when they last got the thank-you SMS (one per 6 hours), and whether AR
    has dealt with it (done_at; a new call opens it again)."""

    __tablename__ = "callback_log"

    phone: Mapped[str] = mapped_column(String(20), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(40), default="")
    client_name: Mapped[str] = mapped_column(Text, default="")
    call_count: Mapped[int] = mapped_column(Integer, default=0)
    sms_count: Mapped[int] = mapped_column(Integer, default=0)
    last_call_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sms_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_call_id: Mapped[str] = mapped_column(String(80), default="")
    last_status: Mapped[str] = mapped_column(String(30), default="")
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # AR closed the To do item
    done_by: Mapped[str | None] = mapped_column(String(80))


class SalesOrder(Base):
    """A Sales Platform order, as its last webhook described it (order.held, order.updated, order.status_changed,
    order.decision_applied). `order` keeps the whole order the Sales Platform sent; the other columns are for lists."""

    __tablename__ = "sales_orders"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # the Sales Platform's internal order id
    so_ref: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(30), default="")
    customer_id: Mapped[str] = mapped_column(String(40), default="")
    customer_name: Mapped[str] = mapped_column(Text, default="")
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    order: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    last_event: Mapped[str] = mapped_column(String(40), default="")
    last_event_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # occurred_at of that event
    not_in_snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_sales_orders_status", "status"),)


class SalesDecision(Base):
    """One AR decision on a held order (release, keep on hold, re-check balance) and its way to the Sales Platform:
    sending (retried) -> sent -> applied | rejected, or failed (refused, or not delivered within 24 hours)."""

    __tablename__ = "sales_decisions"

    decision_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    so_ref: Mapped[str] = mapped_column(String(40), default="")
    action: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str] = mapped_column(String(80))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(12), default="sending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str] = mapped_column(Text, default="")
    result_message: Mapped[str] = mapped_column(Text, default="")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SalesWebhookDelivery(Base):
    """Every Sales Platform delivery id we accepted, so a repeated delivery changes nothing."""

    __tablename__ = "sales_webhook_deliveries"

    delivery_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    event: Mapped[str] = mapped_column(String(40), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistantConversation(Base):
    """An AI assistant conversation. Phase 1 owner = the team login (owner_type 'team', owner_id 'ar' / 'admin');
    employee logins later use owner_type 'employee' without changing the table. Every read filters by owner."""

    __tablename__ = "assistant_conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(12))
    owner_id: Mapped[str] = mapped_column(String(80))
    team_id: Mapped[str] = mapped_column(String(40), default="")
    department_id: Mapped[str | None] = mapped_column(String(40))
    employee_id: Mapped[str | None] = mapped_column(String(80))
    visibility: Mapped[str] = mapped_column(String(12), default="owner")
    created_by: Mapped[str] = mapped_column(String(80), default="")
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    status: Mapped[str] = mapped_column(String(12), default="active")
    message_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistantMessage(Base):
    """One message of a conversation (user or assistant text; `meta` holds what the chat window shows with it)."""

    __tablename__ = "assistant_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assistant_conversations.id", ondelete="CASCADE")
    )
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("conversation_id", "seq", name="uq_assistant_messages_seq"),)


class AssistantContextState(Base):
    """Short-term memory of a conversation: the client being discussed, the working set, filters, last tools."""

    __tablename__ = "assistant_context_state"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assistant_conversations.id", ondelete="CASCADE"), primary_key=True
    )
    focus_client: Mapped[str] = mapped_column(String(200), default="")
    working_set: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    last_tools: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistantMemory(Base):
    """Scope 'summary': the rolling summary of one conversation (deleted with it). Scope 'business': shared business
    memory (policies, terms, approved workflows), changed by the admin login only, never touched by history deletion."""

    __tablename__ = "assistant_memory"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(12))
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assistant_conversations.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(200), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    covers_through_seq: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(80), default="")
    updated_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistantMemoryEvent(Base):
    """What happened to conversations and memory (created, renamed, deleted, cleared, reset...). Never message text."""

    __tablename__ = "assistant_memory_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor: Mapped[str] = mapped_column(String(80), default="")
    owner_type: Mapped[str] = mapped_column(String(12), default="")
    owner_id: Mapped[str] = mapped_column(String(80), default="")
    event: Mapped[str] = mapped_column(String(40))
    conversation_id: Mapped[str | None] = mapped_column(String(36))
    memory_id: Mapped[int | None] = mapped_column(BigInteger)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
