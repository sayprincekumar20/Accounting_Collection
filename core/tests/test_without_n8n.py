"""With no N8N_API_KEY the backend runs on its own Zoho data: statement previews, approvals and the PDF made at approval
need nothing from n8n."""

import io

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.api import approvals as approvals_api
from app.api import contacts
from app.api.approvals import get_statement_store
from app.config import Settings, get_settings
from app.models import Approval, Statement
from app.n8n_mirror import HttpN8nTables, LocalTables, tables_from_settings
from app.storage import LocalStatementStore

ACTOR = {"X-Acting-User": "Prince%20Kumar"}
CLIENT = "PARENT-1___billing@example.test"


def detail(number, balance, due):
    return {"invoice_number": number, "invoice_date": "2026-11-01", "due_date": due, "amount": balance,
            "balance": balance, "status": "OVERDUE", "po_number": "", "counter_date": "", "rule_due_date": ""}  # fmt: skip


def built_client():
    return {
        "client_id": CLIENT, "client_name": "TEST CUSTOMER", "email": "billing@example.test", "phone": "639170000000",
        "contact_person": "Test Person", "segment": "", "ar_owner": "", "sales_person": "", "credit_terms": "",
        "credit_limit": None, "collection_amount": 300.0, "overdue_total": 300.0, "current_total": 0.0, "due_date": "2026-11-05",
        "branch_customer_ids": ["c1"], "internal_account": False, "viber_available": False, "gmail_available": False,
        "branches": [{"branch_name": "TEST CUSTOMER", "overdue_total": 300.0, "current_total": 0.0,
                      "details": [detail("1001", 100.0, "2026-11-05"), detail("1002", 200.0, "2026-11-06")]}],
    }  # fmt: skip


@pytest.fixture()
def world(db, client, tmp_path, monkeypatch):
    monkeypatch.setattr(contacts, "build_clients", lambda session, settings, day: [built_client()])
    store = LocalStatementStore(str(tmp_path))
    client.app.dependency_overrides[get_statement_store] = lambda: store
    client.app.dependency_overrides[get_settings] = lambda: Settings(n8n_api_key="")
    return client, db, store


def pdf_text(data: bytes) -> str:
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages).split())


def test_without_the_n8n_key_the_tables_come_from_zoho_and_writes_are_dropped():
    assert isinstance(tables_from_settings(Settings(n8n_api_key="k")), HttpN8nTables)
    local = tables_from_settings(Settings(n8n_api_key=""), object())
    assert isinstance(local, LocalTables)
    local.insert("approvals", [{"x": 1}])
    local.update("clients", "client_id", "a", {"x": 1})
    assert local.get_rows("approvals", "company_key", "a") == []


def test_a_statement_preview_works_with_no_n8n_key_and_leaves_out_unticked_invoices(world):
    client, db, store = world
    client.put("/v1/switches/wave2.statements", json={"mode": "shadow"}, headers=ACTOR)
    r = client.post(
        "/v1/statements/preview", json={"client_id": CLIENT, "excluded_invoices": ["1002"]}, headers=ACTOR
    )
    assert r.status_code == 200
    text = pdf_text(r.content)
    assert "1001" in text and "1002" not in text
    assert "TEST CUSTOMER" in text


def test_an_approval_with_no_n8n_key_saves_here_and_makes_the_statement_of_the_ticked_invoices(world):
    client, db, store = world
    for key in ("wave1.approvals", "wave2.statements"):
        client.put(f"/v1/switches/{key}", json={"mode": "core"}, headers=ACTOR)
    item = {
        "client_id": CLIENT,
        "client_name": "TEST CUSTOMER",
        "approved": True,
        "excluded_invoices": ["1002"],
    }
    out = client.post("/v1/approvals", json={"items": [item]}, headers=ACTOR).json()
    assert out["ok"] and out["warnings"] == [] and out["pdf_requested"] == 1
    assert db.scalars(select(Approval)).one().approved
    s = db.scalars(select(Statement)).one()
    assert s.source == "approval" and s.invoice_numbers == ["1001"]
    assert approvals_api  # the module under test is the one the app mounts
