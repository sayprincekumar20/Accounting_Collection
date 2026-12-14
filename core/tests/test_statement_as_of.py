"""The statement PDF says "As of" the day Accounting approved or confirmed it (Prince, 14 Dec): approving again on a
later day with unchanged invoices makes a new version dated that day; the same day keeps the one already made."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.models import Statement
from app.services.statements import confirm_statement, current_statement
from app.storage import LocalStatementStore
from tests.fakes import FakeTables
from tests.test_approvals_api import CLIENT, clients_table

FRI = datetime(2026, 12, 11, 5, 38, tzinfo=UTC)  # Friday 11 Dec, 1:38 PM Manila
MON = datetime(2026, 12, 14, 7, 42, tzinfo=UTC)  # Monday 14 Dec, 3:42 PM Manila


def approve(db, store, tables, now):
    data = current_statement(tables, CLIENT, [], now)
    return confirm_statement(db, store, data, client_id=CLIENT, actor="AR", now=now, source="approval")


def test_approving_again_on_a_later_day_dates_the_pdf_that_day(db, tmp_path):
    store, tables = LocalStatementStore(str(tmp_path)), FakeTables({"clients": clients_table()})
    first, _ = approve(db, store, tables, FRI)
    again, created = approve(db, store, tables, MON)
    assert created and (first.version, again.version) == (1, 2)
    assert (first.as_of, again.as_of) == ("12/11/2026", "12/14/2026")
    assert again.confirmed_at == MON


def test_approving_twice_the_same_day_keeps_one_pdf(db, tmp_path):
    store, tables = LocalStatementStore(str(tmp_path)), FakeTables({"clients": clients_table()})
    approve(db, store, tables, FRI)
    _, created = approve(db, store, tables, FRI.replace(hour=8))
    assert not created
    assert len(db.scalars(select(Statement)).all()) == 1
