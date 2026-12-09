"""When Accounting approves a client, the backend makes the statement PDF of the ticked invoices itself, keeps it and
copies it to Google Drive. Nothing is sent to any client."""

import io

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.api.approvals import get_n8n_hooks, get_n8n_tables, get_statement_store
from app.config import Settings, get_settings
from app.models import Statement
from app.senders import gdrive
from app.storage import LocalStatementStore
from tests.fakes import FakeHooks, FakeTables
from tests.test_approvals_api import ACTOR, body, clients_table


def pdf_text(data: bytes) -> str:
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages).split())


class Drive:
    """A stand-in for Google (token + upload)."""

    def __init__(self, fail=False):
        self.posts, self.fail = [], fail

    def post(self, url, **kw):
        self.posts.append(url)
        if "oauth2" in url:
            return R({"access_token": "tok"})
        if self.fail:
            return R({}, 500)
        return R({"id": "drive-file-1"})


class R:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"Drive answered {self.status_code}")

    def json(self):
        return self._d


@pytest.fixture()
def world(db, client, tmp_path):
    tables = FakeTables({"clients": clients_table(), "approvals": [], "approval_batches": []})
    hooks = FakeHooks()
    store = LocalStatementStore(str(tmp_path))
    client.app.dependency_overrides[get_n8n_tables] = lambda: tables
    client.app.dependency_overrides[get_n8n_hooks] = lambda: hooks
    client.app.dependency_overrides[get_statement_store] = lambda: store
    for key in ("wave1.approvals", "wave2.statements"):
        assert client.put(f"/v1/switches/{key}", json={"mode": "core"}, headers=ACTOR).status_code == 200
    return client, hooks, db, store


def test_approving_makes_and_keeps_the_pdf_of_the_ticked_invoices_and_does_not_ask_n8n(world):
    client, hooks, db, store = world
    out = client.post("/v1/approvals", json=body(), headers=ACTOR).json()
    assert out["pdf_requested"] == 1 and out["warnings"] == [] and hooks.calls == []
    s = db.scalars(select(Statement)).one()
    assert (
        s.source == "approval"
        and s.confirmed_by == "Prince Kumar"
        and s.invoice_numbers == ["TEst", "test sampleee"]
    )
    text = pdf_text(store.read(s.file_key))
    assert "ONGOING TEST" not in text and "test sampleee" in text and "PREVIEW" not in text


def test_the_pdf_is_copied_to_drive_when_drive_is_set_up(world, monkeypatch):
    client, hooks, db, store = world
    drive = Drive()
    monkeypatch.setattr(gdrive.httpx, "Client", lambda **kw: drive)
    client.app.dependency_overrides[get_settings] = lambda: Settings(
        gmail_client_id="c", gmail_client_secret="s", gdrive_refresh_token="r", gdrive_folder_id="folder"
    )
    client.post("/v1/approvals", json=body(), headers=ACTOR)
    assert db.scalars(select(Statement)).one().drive_file_id == "drive-file-1"
    assert any("upload/drive" in u for u in drive.posts)


def test_a_drive_failure_keeps_the_approval_and_the_pdf_and_says_so(world, monkeypatch):
    client, hooks, db, store = world
    monkeypatch.setattr(gdrive.httpx, "Client", lambda **kw: Drive(fail=True))
    client.app.dependency_overrides[get_settings] = lambda: Settings(
        gmail_client_id="c", gmail_client_secret="s", gdrive_refresh_token="r", gdrive_folder_id="folder"
    )
    out = client.post("/v1/approvals", json=body(), headers=ACTOR).json()
    assert out["ok"] and out["saved"] == 1 and len(out["warnings"]) == 1
    s = db.scalars(select(Statement)).one()
    assert s.drive_file_id == "" and store.read(s.file_key)


def test_removing_an_approval_makes_no_statement(world):
    client, hooks, db, store = world
    item = body()["items"][0] | {"approved": False}
    client.post("/v1/approvals", json={"items": [item]}, headers=ACTOR)
    assert db.scalars(select(Statement)).all() == []


def test_an_invoice_taken_off_the_pdf_column_is_not_on_the_statement(world):
    client, hooks, db, store = world
    item = body()["items"][0] | {
        "excluded_invoices": [],
        "invoice_plan": {"ONGOING TEST": {"pdf": False, "text": True, "call": True}},
    }
    client.post("/v1/approvals", json={"items": [item]}, headers=ACTOR)
    s = db.scalars(select(Statement)).one()
    assert "ONGOING TEST" not in s.invoice_numbers and len(s.invoice_numbers) == 2


def test_while_statements_are_on_n8n_the_old_pdf_request_is_still_used(world):
    client, hooks, db, store = world
    client.put("/v1/switches/wave2.statements", json={"mode": "n8n"}, headers=ACTOR)
    client.post("/v1/approvals", json=body(), headers=ACTOR)
    assert hooks.calls and db.scalars(select(Statement)).all() == []
