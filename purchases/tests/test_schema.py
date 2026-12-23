"""The migration creates exactly the approved tables, with the safeguards the design relies on."""

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import Base, Event, Vendor

APPROVED = {
    "pur_vendors", "pur_vendor_contacts", "pur_vendor_addresses", "pur_vendor_bank_accounts", "pur_items",
    "pur_accounts", "pur_taxes", "pur_payment_terms", "pur_currencies", "pur_purchase_orders", "pur_purchase_receives", "pur_bills",
    "pur_bill_purchase_orders", "pur_expenses", "pur_recurring_expenses", "pur_recurring_bills",
    "pur_vendor_payments", "pur_vendor_credits", "pur_line_items", "pur_payment_bills", "pur_credit_bills",
    "pur_attachments", "pur_sync_state", "pur_events", "pur_sync_runs", "pur_audit_log",
    "pur_bill_writes", "pur_settings",  # draft bills from the Finance Hub (0004)
}  # fmt: skip


def test_the_migration_creates_exactly_the_approved_tables(db):
    tables = set(inspect(db.get_bind()).get_table_names()) - {"alembic_version"}
    assert tables == APPROVED
    assert {t.name for t in Base.metadata.sorted_tables} == APPROVED


def test_the_models_and_the_migration_agree(migrated_db):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    with create_engine(migrated_db).connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == []


def test_a_zoho_record_can_be_stored_only_once(db):
    db.add(Vendor(zoho_org_id="826683343", zoho_id="V1", contact_name="Acme"))
    db.commit()
    db.add(Vendor(zoho_org_id="826683343", zoho_id="V1", contact_name="Acme again"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_app_rows_without_a_zoho_id_are_allowed_many_times(db):
    db.add_all([Vendor(zoho_org_id="826683343", source="app", contact_name=n) for n in ("A", "B")])
    db.commit()
    assert db.scalar(text("select count(*) from pur_vendors")) == 2


def test_the_same_webhook_event_is_refused_the_second_time(db):
    db.add(Event(module="bills", zoho_id="B1", zoho_modified="2026-12-21T10:00:00+0800"))
    db.commit()
    db.add(Event(module="bills", zoho_id="B1", zoho_modified="2026-12-21T10:00:00+0800"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(
        Event(module="bills", zoho_id="B1", zoho_modified="2026-12-21T10:05:00+0800")
    )  # a newer change is new
    db.commit()


def test_bank_accounts_have_no_column_for_a_full_account_number(db):
    cols = {c["name"] for c in inspect(db.get_bind()).get_columns("pur_vendor_bank_accounts")}
    assert "account_number_last4" in cols
    assert not any(c == "account_number" or c.endswith("account_no") for c in cols)
