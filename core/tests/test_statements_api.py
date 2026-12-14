import io

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.api.approvals import get_client_tables
from app.api.statements import get_store
from app.domain.common import dumps
from app.main import create_app
from app.models import AuditLog, Statement
from app.storage import LocalStatementStore
from tests.fakes import FakeTables

ACTOR = {"X-Acting-User": "Mar%C3%ADa%20Santos"}
CLIENT = "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"


def inv(number, bal, date, due):
    return {
        "invoice_number": number,
        "balance": bal,
        "amount": bal,
        "invoice_date": date,
        "due_date": due,
        "status": "OVERDUE",
    }


def client_row():
    invoices = [
        inv("TEst", 10, "2026-10-08", "2026-10-09"),
        inv("test sampleee", 1.12, "2026-09-29", "2026-09-29"),
        inv("ONGOING TEST", 300, "2026-06-02", "2026-06-02"),
    ]
    return {"id": 1, "client_id": CLIENT, "client_name": "ZOHO FORM TEST ACCOUNT", "excluded_invoices_data": "",
            "branches_data": dumps([{"branch_name": "ZOHO FORM TEST ACCOUNT", "invoice_details": dumps(invoices)}])}  # fmt: skip


def text_of(pdf: bytes) -> str:
    """The text of the PDF on one line (a long value that wraps in its cell still reads as one)."""
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())


@pytest.fixture()
def world(db, client, tmp_path):
    tables = FakeTables({"clients": [client_row()]})
    store = LocalStatementStore(str(tmp_path))
    client.app.dependency_overrides[get_client_tables] = lambda: tables
    client.app.dependency_overrides[get_store] = lambda: store
    return client, tables, db, store, tmp_path


def go_core(client):
    assert (
        client.put("/v1/switches/wave2.statements", json={"mode": "core"}, headers=ACTOR).status_code == 200
    )


def test_a_preview_is_a_pdf_of_the_ticked_invoices_and_saves_nothing(world):
    client, tables, db, store, tmp = world
    r = client.post(
        "/v1/statements/preview",
        json={"client_id": CLIENT, "excluded_invoices": ["ONGOING TEST"]},
        headers=ACTOR,
    )
    assert (
        r.status_code == 200
        and r.headers["content-type"] == "application/pdf"
        and len(r.headers["x-content-hash"]) == 64
    )
    text = text_of(r.content)
    assert "PREVIEW" not in text and "TEst" in text and "ONGOING TEST" not in text and "11.12" in text
    assert db.scalars(select(Statement)).all() == [] and list(tmp.iterdir()) == []


def test_a_preview_needs_the_acting_name_a_known_client_and_something_to_show(world):
    client, *_ = world
    assert client.post("/v1/statements/preview", json={"client_id": CLIENT}).status_code == 400
    assert client.post("/v1/statements/preview", json={"client_id": "NOPE"}, headers=ACTOR).status_code == 404
    everything = {"client_id": CLIENT, "excluded_invoices": ["TEst", "test sampleee", "ONGOING TEST"]}
    assert client.post("/v1/statements/preview", json=everything, headers=ACTOR).status_code == 422


def test_confirming_is_refused_while_the_switch_is_on_n8n(world):
    client, tables, db, store, tmp = world
    r = client.post("/v1/statements/confirm", json={"client_id": CLIENT}, headers=ACTOR)
    assert r.status_code == 409 and db.scalars(select(Statement)).all() == []


def test_confirming_stores_the_final_pdf_as_version_1_with_the_name_and_an_audit_line(world):
    client, tables, db, store, tmp = world
    go_core(client)
    preview = client.post(
        "/v1/statements/preview",
        json={"client_id": CLIENT, "excluded_invoices": ["ONGOING TEST"]},
        headers=ACTOR,
    )
    r = client.post(
        "/v1/statements/confirm",
        json={
            "client_id": CLIENT,
            "excluded_invoices": ["ONGOING TEST"],
            "expected_hash": preview.headers["x-content-hash"],
        },
        headers=ACTOR,
    )
    out = r.json()
    assert r.status_code == 200 and out["created"] is True and out["version"] == 1
    assert (out["confirmed_by"], out["total"], out["invoice_numbers"]) == (
        "María Santos",
        "11.12",
        ["test sampleee", "TEst"],
    )
    row = db.scalars(select(Statement)).one()
    pdf = store.read(row.file_key)
    assert pdf.startswith(b"%PDF") and "PREVIEW" not in text_of(pdf) and "ONGOING TEST" not in text_of(pdf)
    log = db.scalars(select(AuditLog).where(AuditLog.action == "statement.confirmed")).one()
    assert log.actor == "María Santos" and log.subject_id == CLIENT and log.detail["version"] == 1


def test_confirming_what_was_not_changed_again_does_not_make_a_second_version_but_a_change_does(world):
    client, tables, db, store, tmp = world
    go_core(client)
    body = {"client_id": CLIENT, "excluded_invoices": ["ONGOING TEST"]}
    assert client.post("/v1/statements/confirm", json=body, headers=ACTOR).json()["version"] == 1
    again = client.post("/v1/statements/confirm", json=body, headers=ACTOR).json()
    assert again["created"] is False and again["version"] == 1
    changed = client.post(
        "/v1/statements/confirm", json={"client_id": CLIENT, "excluded_invoices": []}, headers=ACTOR
    ).json()
    assert changed["created"] is True and changed["version"] == 2 and changed["total"] == "311.12"
    versions = client.get("/v1/statements", params={"client_id": CLIENT}).json()["items"]
    assert [v["version"] for v in versions] == [2, 1] and len(
        list(tmp.rglob("*.pdf"))
    ) == 2  # every version is kept


def test_a_confirmation_must_match_the_preview_that_was_looked_at(world):
    client, tables, db, store, tmp = world
    go_core(client)
    stale = client.post("/v1/statements/preview", json={"client_id": CLIENT}, headers=ACTOR).headers[
        "x-content-hash"
    ]
    tables.tables["clients"][0]["branches_data"] = dumps(
        [{"branch_name": "X", "invoice_details": dumps([inv("NEW", 99, "2026-11-01", "2026-11-02")])}]
    )
    r = client.post(
        "/v1/statements/confirm", json={"client_id": CLIENT, "expected_hash": stale}, headers=ACTOR
    )
    assert (
        r.status_code == 409
        and "preview it again" in r.json()["detail"]["message"]
        and len(r.json()["detail"]["content_hash"]) == 64
    )
    assert db.scalars(select(Statement)).all() == []


def test_the_latest_confirmed_statement_of_each_client_and_the_file_can_be_read_back(world):
    client, tables, db, store, tmp = world
    go_core(client)
    client.post(
        "/v1/statements/confirm",
        json={"client_id": CLIENT, "excluded_invoices": ["ONGOING TEST"]},
        headers=ACTOR,
    )
    client.post("/v1/statements/confirm", json={"client_id": CLIENT}, headers=ACTOR)
    latest = client.get("/v1/statements/latest").json()["items"]
    assert [(i["client_id"], i["version"]) for i in latest] == [(CLIENT, 2)]
    assert client.get("/v1/statements/latest", params={"client_ids": "OTHER___x"}).json()["items"] == []
    file = client.get(f"/v1/statements/{latest[0]['id']}/file")
    assert (
        file.status_code == 200
        and file.content.startswith(b"%PDF")
        and "ONGOING TEST" in text_of(file.content)
    )
    assert client.get("/v1/statements/99999/file").status_code == 404
    from urllib.parse import unquote

    assert unquote(file.headers["x-file-name"]).startswith("ZOHO FORM TEST ACCOUNT - Statement - 20")
    assert "attachment" in file.headers["content-disposition"] and "PREVIEW" not in text_of(file.content)


def test_the_store_never_leaves_its_folder(tmp_path):
    store = LocalStatementStore(str(tmp_path / "files"))
    store.save("ok/a.pdf", b"x")
    assert store.read("ok/a.pdf") == b"x"
    for bad in ("../escape.pdf", "/etc/passwd", "ok/../../escape.pdf"):
        with pytest.raises(ValueError):
            store.save(bad, b"x")


def test_the_routes_exist(world):
    assert {"/v1/statements/preview", "/v1/statements/confirm"} <= set(create_app().openapi()["paths"])


def test_the_preview_names_its_file_with_the_customer_and_the_as_of_date(world):
    from urllib.parse import unquote

    client = world[0]
    r = client.post(
        "/v1/statements/preview", json={"client_id": CLIENT, "excluded_invoices": []}, headers=ACTOR
    )
    name = unquote(r.headers["x-file-name"])
    assert name.startswith("ZOHO FORM TEST ACCOUNT") and " - Statement - 20" in name and name.endswith(".pdf")


def _stored(db, version, at, total):
    db.add(Statement(client_id=CLIENT, company_key="zoho form test account", client_name="ZOHO FORM TEST ACCOUNT",
                     version=version, content_hash=f"h{version}", file_key=f"k{version}", size_bytes=1,
                     invoice_numbers=["A"], overdue=total, current="-", total=total, as_of="12/01/2026",
                     confirmed_by="AR", confirmed_at=at, source="approval"))  # fmt: skip
    db.commit()


def test_each_client_also_gets_the_last_pdf_approved_before_this_week(world):
    """Collection Approvals shows two PDFs: the current one and the last one from before this week (Prince, 14 Dec)."""
    from datetime import UTC, datetime, timedelta

    client, tables, db, store, tmp = world
    now = datetime.now(UTC)
    _stored(db, 1, now - timedelta(days=30), "300.00")
    _stored(db, 2, now - timedelta(days=20), "200.00")
    _stored(db, 3, now, "100.00")
    item = client.get("/v1/statements/latest").json()["items"][0]
    assert (item["version"], item["previous"]["version"], item["previous"]["total"]) == (3, 2, "200.00")


def test_without_an_earlier_pdf_there_is_no_previous_one(world):
    from datetime import UTC, datetime

    client, tables, db, store, tmp = world
    _stored(db, 1, datetime.now(UTC), "100.00")
    assert client.get("/v1/statements/latest").json()["items"][0]["previous"] is None


def test_a_client_not_approved_again_has_its_old_pdf_as_latest_and_the_same_as_previous(world):
    from datetime import UTC, datetime, timedelta

    client, tables, db, store, tmp = world
    _stored(db, 1, datetime.now(UTC) - timedelta(days=20), "200.00")
    item = client.get("/v1/statements/latest").json()["items"][0]
    assert item["version"] == 1 and item["previous"]["version"] == 1
