"""The weekly Contacts-to-Fix spreadsheet for AR: always a dashboard alert; the email is held while outbound is locked."""

import csv
import io
from datetime import UTC, datetime

from sqlalchemy import select

from app.config import Settings
from app.engine.fix_csv import HEADER, fix_csv, send_weekly_fix_csv
from app.models import EngineAlert
from app.outbound import OutboundDisabled

ITEMS = [
    {"payer_name": "Zed Foods", "code": "NO_MOBILE", "label": "No mobile number", "detail": "INV-2", "how_to_fix": "Add a mobile", "chain": ""},
    {"payer_name": "Alpha Mart", "code": "LOOP", "label": "Parent loop", "detail": "INV-1", "how_to_fix": "Fix parent", "chain": "A > B > A"},
]  # fmt: skip
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


def test_csv_has_the_dashboard_columns_sorted_by_problem_then_client():
    rows = list(csv.reader(io.StringIO(fix_csv(ITEMS))))
    assert rows[0] == HEADER == ["Client", "Problem", "Accounts involved", "Invoices", "How to fix", "Code"]
    assert [r[0] for r in rows[1:]] == [
        "Zed Foods",
        "Alpha Mart",
    ]  # "No mobile number" sorts before "Parent loop"


def test_locked_outbound_keeps_the_file_off_email_but_still_tells_ar_on_the_dashboard(db):
    def locked(*a, **k):
        raise OutboundDisabled("locked")

    out = send_weekly_fix_csv(db, Settings(ar_report_email="ar@example.com"), ITEMS, NOW, send=locked)
    assert out == {"items": 2, "emailed": False, "why": "outbound locked"}
    a = db.scalar(select(EngineAlert).where(EngineAlert.category == "fix_csv"))
    assert a.status == "open" and "2" in a.title and "Zed" not in a.detail


def test_email_goes_to_the_ar_address_with_the_csv_attached(db):
    got = {}

    def send(**kw):
        got.update(kw)
        return {"provider_id": "g1"}

    out = send_weekly_fix_csv(db, Settings(ar_report_email="ar@example.com"), ITEMS, NOW, send=send)
    assert out["emailed"] is True and got["to"] == "ar@example.com"
    name, data = got["attachment"]
    assert name.endswith(".csv") and b"Alpha Mart" in data


def test_without_an_ar_address_nothing_is_sent(db):
    out = send_weekly_fix_csv(db, Settings(), ITEMS, NOW, send=lambda **k: 1 / 0)
    assert out["emailed"] is False and out["why"] == "AR_REPORT_EMAIL is not set"
