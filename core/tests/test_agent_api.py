import pytest
from sqlalchemy import func, select

from app.api.agent import get_agent_model, get_agent_zoho
from app.models import ClientMessage, ReplyDraft
from tests.fakes_agent import FakeZoho, ScriptedModel
from tests.test_context_api import CID, KEY, fake_client

ACTOR = {"X-Acting-User": "Prince%20Kumar"}


@pytest.fixture()
def api(client, monkeypatch):
    monkeypatch.setattr("app.api.context.build_clients", lambda *a, **k: [fake_client()])
    monkeypatch.setattr("app.api.approvals.build_clients", lambda *a, **k: [fake_client()])
    model = ScriptedModel(
        script=[("", [("submit_reply", {"reply_text": "Thanks, noted.", "summary": "ack"})])]
    )
    client.app.dependency_overrides[get_agent_model] = lambda: model
    client.app.dependency_overrides[get_agent_zoho] = lambda: FakeZoho()
    client.headers.update(KEY)
    return client


def body(**over):
    return {
        "client_id": CID,
        "channel": "email",
        "message": "we will pay friday",
        "external_id": "g1",
        **over,
    }


def test_reply_becomes_a_draft_and_the_inbound_message_is_stored(api, db):
    r = api.post("/v1/agent/replies", json=body())
    assert r.status_code == 201 and r.json()["draft"]["status"] == "draft"
    assert r.json()["draft"]["reply_text"] == "Thanks, noted."
    assert db.scalar(select(func.count()).select_from(ClientMessage)) == 1


def test_same_email_twice_does_not_run_the_agent_twice(api, db):
    api.post("/v1/agent/replies", json=body())
    r = api.post("/v1/agent/replies", json=body())
    assert r.json()["duplicate"] is True
    assert db.scalar(select(func.count()).select_from(ReplyDraft)) == 1


def test_unknown_client_is_404(api):
    assert api.post("/v1/agent/replies", json=body(client_id="NOPE___n@x.ph")).status_code == 404


def test_missing_openai_key_is_503_not_a_crash(client, monkeypatch):
    monkeypatch.setattr("app.api.context.build_clients", lambda *a, **k: [fake_client()])
    client.headers.update(KEY)
    client.app.dependency_overrides[get_agent_zoho] = lambda: FakeZoho()
    assert client.post("/v1/agent/replies", json=body()).status_code == 503


def test_review_approves_but_never_sends(api, db):
    d = api.post("/v1/agent/replies", json=body()).json()["draft"]
    r = api.patch(f"/v1/agent/drafts/{d['id']}", json={"status": "approved"}, headers=ACTOR)
    assert (
        r.status_code == 200
        and r.json()["status"] == "approved"
        and r.json()["reviewed_by"] == "Prince Kumar"
    )
    assert (
        api.patch(f"/v1/agent/drafts/{d['id']}", json={"status": "rejected"}, headers=ACTOR).status_code
        == 409
    )
    assert api.get("/v1/agent/drafts?status=sent").json()["count"] == 0


def test_review_needs_a_named_person(api):
    d = api.post("/v1/agent/replies", json=body()).json()["draft"]
    assert api.patch(f"/v1/agent/drafts/{d['id']}", json={"status": "approved"}).status_code == 400


def test_endpoints_need_the_service_key(client):
    assert client.get("/v1/agent/drafts", headers={"X-API-Key": "x"}).status_code == 401
