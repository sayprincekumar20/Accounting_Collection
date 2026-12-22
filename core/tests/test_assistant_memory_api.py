"""Assistant conversations and memory (Prince, 22 Dec 2026): stored per owner, isolated, deletable, business memory
separate and admin-only to change."""

import uuid

from sqlalchemy import func, select

AR = {
    "X-Owner-Type": "team",
    "X-Owner-Id": "ar",
    "X-Owner-Team": "ar",
    "X-Owner-Role": "member",
    "X-Acting-User": "Ana%20(AR%20login)",
}
ADMIN = {"X-Owner-Type": "team", "X-Owner-Id": "admin", "X-Owner-Team": "admin", "X-Owner-Role": "admin", "X-Acting-User": "Prince%20(admin%20login)"}  # fmt: skip
BASE = "/v1/assistant"


def new_convo(client, headers=AR, title="Overdue this week"):
    cid = str(uuid.uuid4())
    r = client.put(f"{BASE}/conversations/{cid}", json={"title": title}, headers=headers)
    assert r.status_code == 200, r.text
    return cid


def add(client, cid, *msgs, headers=AR):
    r = client.post(f"{BASE}/conversations/{cid}/messages", json={"messages": list(msgs)}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_owner_headers_are_required(client):
    assert client.get(f"{BASE}/conversations").status_code == 400


def test_create_save_and_load_again_from_another_device(client):
    cid = new_convo(client)
    add(
        client,
        cid,
        {"role": "user", "content": "Who is overdue?"},
        {
            "role": "assistant",
            "content": "12 clients.",
            "meta": {"tools": [{"id": "find_clients", "status": "done"}]},
        },
    )
    # another device = a new client with the same login
    from fastapi.testclient import TestClient

    other = TestClient(client.app, headers={"X-API-Key": "test-key"})
    listed = other.get(f"{BASE}/conversations", headers=AR).json()["items"]
    assert [c["id"] for c in listed] == [cid]
    assert listed[0]["title"] == "Overdue this week" and listed[0]["message_count"] == 2
    full = other.get(f"{BASE}/conversations/{cid}", headers=AR).json()
    assert [m["content"] for m in full["messages"]] == ["Who is overdue?", "12 clients."]
    assert [m["seq"] for m in full["messages"]] == [1, 2]
    assert full["messages"][1]["meta"]["tools"][0]["id"] == "find_clients"


def test_one_login_cannot_see_or_change_another_logins_conversations(client):
    cid = new_convo(client, AR)
    add(client, cid, {"role": "user", "content": "secret AR question"})
    assert client.get(f"{BASE}/conversations", headers=ADMIN).json()["items"] == []
    for method, url, body in [
        ("get", f"{BASE}/conversations/{cid}", None),
        ("patch", f"{BASE}/conversations/{cid}", {"title": "x"}),
        ("delete", f"{BASE}/conversations/{cid}", None),
        ("post", f"{BASE}/conversations/{cid}/messages", {"messages": [{"role": "user", "content": "x"}]}),
        ("put", f"{BASE}/conversations/{cid}/context", {"focus_client": "x"}),
        ("put", f"{BASE}/conversations/{cid}/summary", {"content": "x", "covers_through_seq": 1}),
        ("put", f"{BASE}/conversations/{cid}", {"title": "taken"}),  # the id cannot be claimed either
    ]:
        r = client.request(method.upper(), url, json=body, headers=ADMIN)
        assert r.status_code == 404, (method, url, r.status_code)
    assert client.get(f"{BASE}/search", params={"q": "secret"}, headers=ADMIN).json()["items"] == []
    client.delete(f"{BASE}/conversations", params={"confirm": "true"}, headers=ADMIN)
    assert client.get(f"{BASE}/conversations/{cid}", headers=AR).status_code == 200


def test_rename_archive_restore_and_search(client):
    cid = new_convo(client)
    add(client, cid, {"role": "user", "content": "Why was Siargao Inn not texted?"})
    assert (
        client.patch(f"{BASE}/conversations/{cid}", json={"title": "Siargao check"}, headers=AR).status_code
        == 200
    )
    assert (
        client.patch(f"{BASE}/conversations/{cid}", json={"status": "archived"}, headers=AR).json()["status"]
        == "archived"
    )
    assert client.get(f"{BASE}/conversations", headers=AR).json()["items"] == []
    archived = client.get(f"{BASE}/conversations", params={"status": "archived"}, headers=AR).json()["items"]
    assert archived[0]["title"] == "Siargao check"
    hits = client.get(f"{BASE}/search", params={"q": "siargao"}, headers=AR).json()["items"]
    assert hits[0]["id"] == cid and "Siargao" in hits[0]["snippet"]
    client.patch(f"{BASE}/conversations/{cid}", json={"status": "active"}, headers=AR)
    assert len(client.get(f"{BASE}/conversations", headers=AR).json()["items"]) == 1


def test_delete_removes_messages_summary_and_context_and_records_only_the_event(client, db):
    from app.models import (
        AssistantContextState,
        AssistantConversation,
        AssistantMemory,
        AssistantMemoryEvent,
        AssistantMessage,
    )

    cid = new_convo(client)
    add(client, cid, {"role": "user", "content": "private text"})
    client.put(
        f"{BASE}/conversations/{cid}/summary",
        json={"content": "summary text", "covers_through_seq": 1},
        headers=AR,
    )
    client.put(
        f"{BASE}/conversations/{cid}/context",
        json={"focus_client": "Acme", "working_set": {"ids": ["A___1"], "label": "x"}},
        headers=AR,
    )
    assert client.delete(f"{BASE}/conversations/{cid}", headers=AR).status_code == 200
    db.expire_all()
    for model in (AssistantConversation, AssistantMessage, AssistantContextState):
        assert db.scalar(select(func.count()).select_from(model)) == 0, model
    assert db.scalar(select(func.count()).select_from(AssistantMemory)) == 0
    events = db.scalars(select(AssistantMemoryEvent).where(AssistantMemoryEvent.conversation_id == cid)).all()
    assert any(e.event == "conversation_deleted" for e in events)
    assert all("private text" not in str(e.detail) and "summary text" not in str(e.detail) for e in events)


def test_clear_all_needs_confirmation_and_keeps_business_memory_and_business_records(client, db):
    from app.models import AssistantMemory, AuditLog

    db.add(AuditLog(actor="x", action="approval.saved", subject_type="client", subject_id="A___1", detail={}))
    db.commit()
    client.post(
        f"{BASE}/business-memory",
        json={"title": "Terms", "content": "Net 30 means due 30 days after invoice."},
        headers=ADMIN,
    )
    for _ in range(2):
        add(client, new_convo(client), {"role": "user", "content": "hi"})
    assert client.delete(f"{BASE}/conversations", headers=AR).status_code == 400  # no confirm
    r = client.delete(f"{BASE}/conversations", params={"confirm": "true"}, headers=AR)
    assert r.json()["deleted"] == 2
    assert client.get(f"{BASE}/conversations", headers=AR).json()["items"] == []
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(AuditLog)) == 1
    assert (
        db.scalar(
            select(func.count()).select_from(AssistantMemory).where(AssistantMemory.scope == "business")
        )
        == 1
    )


def test_memory_reset_clears_summaries_and_context_but_keeps_messages(client):
    cid = new_convo(client)
    add(client, cid, {"role": "user", "content": "hello"})
    client.put(
        f"{BASE}/conversations/{cid}/summary", json={"content": "s", "covers_through_seq": 1}, headers=AR
    )
    client.put(f"{BASE}/conversations/{cid}/context", json={"focus_client": "Acme"}, headers=AR)
    r = client.post(f"{BASE}/memory/reset", json={"conversation_id": cid}, headers=AR)
    assert r.status_code == 200
    full = client.get(f"{BASE}/conversations/{cid}", headers=AR).json()
    assert full["summary"] is None and full["context"] is None
    assert [m["content"] for m in full["messages"]] == ["hello"]
    # reset all of this login
    client.put(f"{BASE}/conversations/{cid}/context", json={"focus_client": "Beta"}, headers=AR)
    assert client.post(f"{BASE}/memory/reset", json={}, headers=AR).json()["reset"] == 1


def test_summary_and_context_round_trip(client):
    cid = new_convo(client)
    add(client, cid, {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"})
    client.put(
        f"{BASE}/conversations/{cid}/summary",
        json={"content": "Discussed Acme.", "covers_through_seq": 2},
        headers=AR,
    )
    client.put(
        f"{BASE}/conversations/{cid}/summary",
        json={"content": "Discussed Acme and Beta.", "covers_through_seq": 2},
        headers=AR,
    )
    client.put(f"{BASE}/conversations/{cid}/context", json={"focus_client": "Acme", "working_set": {"ids": ["A___1"], "label": "overdue"}, "last_tools": [{"id": "get_client"}]}, headers=AR)  # fmt: skip
    full = client.get(f"{BASE}/conversations/{cid}", headers=AR).json()
    assert full["summary"]["content"] == "Discussed Acme and Beta." and full["summary"]["version"] == 2
    assert full["context"]["focus_client"] == "Acme" and full["context"]["working_set"]["ids"] == ["A___1"]


def test_message_meta_update_for_a_confirmation(client):
    cid = new_convo(client)
    add(
        client,
        cid,
        {
            "role": "assistant",
            "content": "Confirm?",
            "meta": {"confirm": {"id": "approve_clients", "state": "pending"}},
        },
    )
    r = client.patch(f"{BASE}/conversations/{cid}/messages/1", json={"confirm_state": "done"}, headers=AR)
    assert r.status_code == 200
    m = client.get(f"{BASE}/conversations/{cid}", headers=AR).json()["messages"][0]
    assert m["meta"]["confirm"]["state"] == "done"


def test_business_memory_is_read_by_all_and_changed_by_admin_only(client):
    assert (
        client.post(f"{BASE}/business-memory", json={"title": "x", "content": "y"}, headers=AR).status_code
        == 403
    )
    r = client.post(
        f"{BASE}/business-memory",
        json={"title": "Reminder week", "content": "Monday to Sunday."},
        headers=ADMIN,
    )
    mid = r.json()["id"]
    assert [m["title"] for m in client.get(f"{BASE}/business-memory", headers=AR).json()["items"]] == [
        "Reminder week"
    ]
    assert (
        client.patch(f"{BASE}/business-memory/{mid}", json={"content": "Mon-Sun"}, headers=AR).status_code
        == 403
    )
    assert (
        client.patch(f"{BASE}/business-memory/{mid}", json={"content": "Mon-Sun"}, headers=ADMIN).json()[
            "version"
        ]
        == 2
    )
    assert client.delete(f"{BASE}/business-memory/{mid}", headers=AR).status_code == 403
    assert client.delete(f"{BASE}/business-memory/{mid}", headers=ADMIN).status_code == 200
    assert client.get(f"{BASE}/business-memory", headers=AR).json()["items"] == []


def test_ownership_columns_are_ready_for_employee_logins(client, db):
    from app.models import AssistantConversation

    cid = new_convo(client)
    row = db.get(AssistantConversation, uuid.UUID(cid))
    assert (row.owner_type, row.owner_id, row.team_id, row.visibility) == ("team", "ar", "ar", "owner")
    assert row.employee_id is None and row.department_id is None and row.created_by == "Ana (AR login)"
