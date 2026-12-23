"""purchases_db tables, exactly as approved in core/docs/DATABASE.md (PR #146). Phase 1: a read-only copy of Zoho Books
Purchases. Column names follow Zoho's field names so Phase 2 (entry in the app) needs no redesign."""

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

Money = Numeric(18, 2)
Rate = Numeric(18, 6)


class Base(DeclarativeBase):
    pass


class Synced:
    """Common columns of every table copied from Zoho (marked * in DATABASE.md)."""

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(10), default="zoho", server_default="zoho")
    zoho_org_id: Mapped[str] = mapped_column(String(30))
    zoho_id: Mapped[str | None] = mapped_column(String(40))
    zoho_last_modified: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    synced_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_in_zoho: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    created_by: Mapped[str] = mapped_column(String(80), default="zoho-sync", server_default="zoho-sync")
    updated_by: Mapped[str] = mapped_column(String(80), default="zoho-sync", server_default="zoho-sync")

    @declared_attr.directive
    def __table_args__(cls) -> tuple:  # noqa: N805
        return (
            UniqueConstraint("zoho_org_id", "zoho_id", name=f"uq_{cls.__tablename__}_zoho"),
            *getattr(cls, "_extra_args", ()),
        )


def vendor_fk() -> Mapped[int | None]:
    return mapped_column(ForeignKey("pur_vendors.id"), index=True)


# Reference data


class Vendor(Synced, Base):
    __tablename__ = "pur_vendors"
    _extra_args = (Index("ix_pur_vendors_name", "contact_name"), Index("ix_pur_vendors_status", "status"))
    contact_name: Mapped[str] = mapped_column(String(300))
    company_name: Mapped[str | None] = mapped_column(String(300))
    vendor_display_name: Mapped[str | None] = mapped_column(String(300))
    tax_reg_no: Mapped[str | None] = mapped_column(String(60))
    email: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(60))
    mobile: Mapped[str | None] = mapped_column(String(60))
    website: Mapped[str | None] = mapped_column(String(300))
    currency_code: Mapped[str | None] = mapped_column(String(10))
    payment_terms: Mapped[int | None] = mapped_column(Integer)
    payment_terms_label: Mapped[str | None] = mapped_column(String(100))
    outstanding_payable_amount: Mapped[Decimal | None] = mapped_column(Money)
    unused_credits_payable_amount: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[str | None] = mapped_column(String(20))


class VendorContact(Synced, Base):
    __tablename__ = "pur_vendor_contacts"
    vendor_id: Mapped[int | None] = vendor_fk()
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(60))
    mobile: Mapped[str | None] = mapped_column(String(60))
    designation: Mapped[str | None] = mapped_column(String(100))
    is_primary_contact: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class VendorAddress(Synced, Base):
    __tablename__ = "pur_vendor_addresses"
    vendor_id: Mapped[int | None] = vendor_fk()
    address_type: Mapped[str] = mapped_column(String(20))
    attention: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(Text)
    street2: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    zip: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(60))


class VendorBankAccount(Synced, Base):
    """Full account numbers are never stored: only the last 4 digits (and `raw` without the number)."""

    __tablename__ = "pur_vendor_bank_accounts"
    vendor_id: Mapped[int | None] = vendor_fk()
    bank_name: Mapped[str | None] = mapped_column(String(200))
    account_holder_name: Mapped[str | None] = mapped_column(String(200))
    account_number_last4: Mapped[str | None] = mapped_column(String(4))
    ifsc_or_routing: Mapped[str | None] = mapped_column(String(40))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class Item(Synced, Base):
    __tablename__ = "pur_items"
    _extra_args = (Index("ix_pur_items_name", "name"), Index("ix_pur_items_sku", "sku"))
    name: Mapped[str] = mapped_column(String(300))
    sku: Mapped[str | None] = mapped_column(String(100))
    unit: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    purchase_rate: Mapped[Decimal | None] = mapped_column(Rate)
    purchase_account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    purchase_tax_id: Mapped[int | None] = mapped_column(ForeignKey("pur_taxes.id"))
    item_type: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str | None] = mapped_column(String(20))


class Account(Synced, Base):
    __tablename__ = "pur_accounts"
    _extra_args = (Index("ix_pur_accounts_type", "account_type"),)
    account_name: Mapped[str] = mapped_column(String(300))
    account_code: Mapped[str | None] = mapped_column(String(40))
    account_type: Mapped[str | None] = mapped_column(String(60))
    currency_code: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str | None] = mapped_column(String(20))


class Tax(Synced, Base):
    __tablename__ = "pur_taxes"
    tax_name: Mapped[str] = mapped_column(String(200))
    tax_percentage: Mapped[Decimal | None] = mapped_column(Rate)
    tax_type: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str | None] = mapped_column(String(20))


class PaymentTerm(Synced, Base):
    __tablename__ = "pur_payment_terms"
    payment_terms_label: Mapped[str] = mapped_column(String(100))
    payment_terms: Mapped[int | None] = mapped_column(Integer)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class Currency(Synced, Base):
    __tablename__ = "pur_currencies"
    currency_code: Mapped[str] = mapped_column(String(10))
    currency_name: Mapped[str | None] = mapped_column(String(100))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Rate)
    is_base_currency: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


# Documents


class PurchaseOrder(Synced, Base):
    __tablename__ = "pur_purchase_orders"
    _extra_args = (
        Index("ix_pur_po_date", "date"),
        Index("ix_pur_po_status", "status"),
        Index("ix_pur_po_number", "purchaseorder_number"),
    )
    purchaseorder_number: Mapped[str | None] = mapped_column(String(60))
    vendor_id: Mapped[int | None] = vendor_fk()
    date: Mapped[dt.date | None] = mapped_column(Date)
    delivery_date: Mapped[dt.date | None] = mapped_column(Date)
    reference_number: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str | None] = mapped_column(String(30))
    billed_status: Mapped[str | None] = mapped_column(String(30))
    received_status: Mapped[str | None] = mapped_column(String(30))
    currency_code: Mapped[str | None] = mapped_column(String(10))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Rate)
    sub_total: Mapped[Decimal | None] = mapped_column(Money)
    tax_total: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    delivery_address: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    terms: Mapped[str | None] = mapped_column(Text)


class PurchaseReceive(Synced, Base):
    """Goods received against a purchase order (Zoho's Purchase Receives). Lines: pur_line_items, purchase_receive."""

    __tablename__ = "pur_purchase_receives"
    _extra_args = (Index("ix_pur_receives_date", "date"), Index("ix_pur_receives_po", "purchaseorder_id"))
    purchasereceive_number: Mapped[str | None] = mapped_column(String(60))
    purchaseorder_id: Mapped[int | None] = mapped_column(ForeignKey("pur_purchase_orders.id"))
    purchaseorder_number: Mapped[str | None] = mapped_column(String(60))
    vendor_id: Mapped[int | None] = vendor_fk()
    date: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str | None] = mapped_column(String(30))
    billed_status: Mapped[str | None] = mapped_column(String(30))
    quantity_total: Mapped[Decimal | None] = mapped_column(Rate)
    notes: Mapped[str | None] = mapped_column(Text)


class Bill(Synced, Base):
    __tablename__ = "pur_bills"
    _extra_args = (
        Index("ix_pur_bills_date", "date"),
        Index("ix_pur_bills_due", "due_date"),
        Index("ix_pur_bills_status", "status"),
        Index("ix_pur_bills_number", "bill_number"),
    )
    bill_number: Mapped[str | None] = mapped_column(String(60))
    vendor_id: Mapped[int | None] = vendor_fk()
    date: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    reference_number: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str | None] = mapped_column(String(30))
    currency_code: Mapped[str | None] = mapped_column(String(10))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Rate)
    sub_total: Mapped[Decimal | None] = mapped_column(Money)
    tax_total: Mapped[Decimal | None] = mapped_column(Money)
    adjustment: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    balance: Mapped[Decimal | None] = mapped_column(Money)
    notes: Mapped[str | None] = mapped_column(Text)
    terms: Mapped[str | None] = mapped_column(Text)


class BillPurchaseOrder(Base):
    __tablename__ = "pur_bill_purchase_orders"
    __table_args__ = (UniqueConstraint("bill_id", "purchaseorder_id", name="uq_pur_bill_po"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("pur_bills.id", ondelete="CASCADE"))
    purchaseorder_id: Mapped[int] = mapped_column(ForeignKey("pur_purchase_orders.id", ondelete="CASCADE"))


class Expense(Synced, Base):
    __tablename__ = "pur_expenses"
    _extra_args = (Index("ix_pur_expenses_date", "date"), Index("ix_pur_expenses_account", "account_id"))
    date: Mapped[dt.date | None] = mapped_column(Date)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    paid_through_account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    vendor_id: Mapped[int | None] = vendor_fk()
    amount: Mapped[Decimal | None] = mapped_column(Money)
    sub_total: Mapped[Decimal | None] = mapped_column(Money)
    tax_id: Mapped[int | None] = mapped_column(ForeignKey("pur_taxes.id"))
    tax_amount: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    is_billable: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    customer_name: Mapped[str | None] = mapped_column(String(300))
    reference_number: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(30))


class RecurringExpense(Synced, Base):
    __tablename__ = "pur_recurring_expenses"
    _extra_args = (Index("ix_pur_rexp_status", "status"), Index("ix_pur_rexp_next", "next_date"))
    recurrence_name: Mapped[str | None] = mapped_column(String(200))
    repeat_every: Mapped[int | None] = mapped_column(Integer)
    recurrence_frequency: Mapped[str | None] = mapped_column(String(20))
    start_date: Mapped[dt.date | None] = mapped_column(Date)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    next_date: Mapped[dt.date | None] = mapped_column(Date)
    last_created_date: Mapped[dt.date | None] = mapped_column(Date)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    paid_through_account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    vendor_id: Mapped[int | None] = vendor_fk()
    amount: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[str | None] = mapped_column(String(20))


class RecurringBill(Synced, Base):
    __tablename__ = "pur_recurring_bills"
    _extra_args = (Index("ix_pur_rbill_status", "status"), Index("ix_pur_rbill_next", "next_date"))
    recurrence_name: Mapped[str | None] = mapped_column(String(200))
    repeat_every: Mapped[int | None] = mapped_column(Integer)
    recurrence_frequency: Mapped[str | None] = mapped_column(String(20))
    start_date: Mapped[dt.date | None] = mapped_column(Date)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    next_date: Mapped[dt.date | None] = mapped_column(Date)
    last_created_date: Mapped[dt.date | None] = mapped_column(Date)
    vendor_id: Mapped[int | None] = vendor_fk()
    total: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[str | None] = mapped_column(String(20))


class VendorPayment(Synced, Base):
    __tablename__ = "pur_vendor_payments"
    _extra_args = (Index("ix_pur_vpay_date", "date"),)
    payment_number: Mapped[str | None] = mapped_column(String(60))
    vendor_id: Mapped[int | None] = vendor_fk()
    date: Mapped[dt.date | None] = mapped_column(Date)
    amount: Mapped[Decimal | None] = mapped_column(Money)
    payment_mode: Mapped[str | None] = mapped_column(String(60))
    paid_through_account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    reference_number: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    unused_amount: Mapped[Decimal | None] = mapped_column(Money)
    currency_code: Mapped[str | None] = mapped_column(String(10))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Rate)


class VendorCredit(Synced, Base):
    __tablename__ = "pur_vendor_credits"
    _extra_args = (Index("ix_pur_vcred_date", "date"), Index("ix_pur_vcred_status", "status"))
    vendor_credit_number: Mapped[str | None] = mapped_column(String(60))
    vendor_id: Mapped[int | None] = vendor_fk()
    date: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str | None] = mapped_column(String(30))
    reference_number: Mapped[str | None] = mapped_column(String(100))
    currency_code: Mapped[str | None] = mapped_column(String(10))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Rate)
    sub_total: Mapped[Decimal | None] = mapped_column(Money)
    tax_total: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    balance: Mapped[Decimal | None] = mapped_column(Money)
    notes: Mapped[str | None] = mapped_column(Text)


class LineItem(Base):
    """Lines of POs, bills, expenses, vendor credits and recurring profiles; replaced as a whole set with the parent."""

    __tablename__ = "pur_line_items"
    __table_args__ = (Index("ix_pur_lines_parent", "parent_type", "parent_id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    parent_type: Mapped[str] = mapped_column(String(30))
    parent_id: Mapped[int] = mapped_column(BigInteger)
    zoho_line_item_id: Mapped[str | None] = mapped_column(String(40))
    item_order: Mapped[int | None] = mapped_column(Integer)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("pur_items.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("pur_accounts.id"))
    name: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Rate)
    unit: Mapped[str | None] = mapped_column(String(40))
    rate: Mapped[Decimal | None] = mapped_column(Rate)
    discount: Mapped[Decimal | None] = mapped_column(Money)
    tax_id: Mapped[int | None] = mapped_column(ForeignKey("pur_taxes.id"))
    tax_percentage: Mapped[Decimal | None] = mapped_column(Rate)
    item_total: Mapped[Decimal | None] = mapped_column(Money)
    quantity_billed: Mapped[Decimal | None] = mapped_column(Rate)
    quantity_received: Mapped[Decimal | None] = mapped_column(Rate)


class PaymentBill(Base):
    __tablename__ = "pur_payment_bills"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("pur_vendor_payments.id", ondelete="CASCADE"), index=True
    )
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("pur_bills.id"), index=True)
    zoho_bill_payment_id: Mapped[str | None] = mapped_column(String(40))
    amount_applied: Mapped[Decimal | None] = mapped_column(Money)
    date: Mapped[dt.date | None] = mapped_column(Date)


class CreditBill(Base):
    __tablename__ = "pur_credit_bills"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    vendor_credit_id: Mapped[int] = mapped_column(
        ForeignKey("pur_vendor_credits.id", ondelete="CASCADE"), index=True
    )
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("pur_bills.id"), index=True)
    zoho_credit_bill_id: Mapped[str | None] = mapped_column(String(40))
    amount_applied: Mapped[Decimal | None] = mapped_column(Money)
    date: Mapped[dt.date | None] = mapped_column(Date)


class Attachment(Base):
    __tablename__ = "pur_attachments"
    __table_args__ = (Index("ix_pur_attach_parent", "parent_type", "parent_id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    parent_type: Mapped[str] = mapped_column(String(30))
    parent_id: Mapped[int] = mapped_column(BigInteger)
    file_name: Mapped[str] = mapped_column(String(300))
    file_type: Mapped[str | None] = mapped_column(String(60))
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    zoho_document_id: Mapped[str | None] = mapped_column(String(40))
    storage_key: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# Sync and operations


class SyncState(Base):
    __tablename__ = "pur_sync_state"
    module: Mapped[str] = mapped_column(String(40), primary_key=True)
    import_status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    import_cursor: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    last_modified_seen: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_pull_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_weekly_check_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Where a nightly / weekly run stopped (kind, page, window, ids seen): the next run continues there.
    sweep_cursor: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    records_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Event(Base):
    """Webhook queue. A repeat of the same (module, record, modified time) is refused by the unique key."""

    __tablename__ = "pur_events"
    __table_args__ = (
        UniqueConstraint("module", "zoho_id", "zoho_modified", name="uq_pur_events_key"),
        Index("ix_pur_events_due", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    received_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    module: Mapped[str] = mapped_column(String(40))
    zoho_id: Mapped[str] = mapped_column(String(40))
    zoho_modified: Mapped[str] = mapped_column(String(40), default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default="received", server_default="received")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class SyncRun(Base):
    __tablename__ = "pur_sync_runs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20))
    module: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="running", server_default="running")
    calls_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unchanged: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deleted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    errors: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")


class AuditLog(Base):
    __tablename__ = "pur_audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(80), index=True)
    subject_type: Mapped[str | None] = mapped_column(String(40))
    subject_id: Mapped[str | None] = mapped_column(String(200))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    request_id: Mapped[str | None] = mapped_column(String(64))


class BillWrite(Base):
    """One Save of a draft bill. The request id comes from the form, so pressing Save twice, or trying again after a
    lost connection, is the same save and can never make a second bill.

    state: sent (Zoho may have it), done, failed (Zoho refused it, or it never left), unknown (no clear answer: the
    next try first looks in Zoho), not_draft (Zoho saved it as something else than a draft: writes are locked)."""

    __tablename__ = "pur_bill_writes"
    __table_args__ = (
        UniqueConstraint("request_id", name="uq_pur_bill_writes_request"),
        Index("ix_pur_bill_writes_state", "state"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(80))
    zoho_id: Mapped[str | None] = mapped_column(String(40))
    vendor_zoho_id: Mapped[str | None] = mapped_column(String(40))
    bill_number: Mapped[str | None] = mapped_column(String(60))
    body_hash: Mapped[str] = mapped_column(String(64))
    body: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    expected_modified: Mapped[str | None] = mapped_column(String(40))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Setting(Base):
    __tablename__ = "pur_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(String(80))


MODULES = (
    "vendors",
    "items",
    "accounts",
    "taxes",
    "payment_terms",
    "currencies",
    "purchase_orders",
    "purchase_receives",
    "bills",
    "expenses",
    "recurring_expenses",
    "recurring_bills",
    "vendor_payments",
    "vendor_credits",
)
