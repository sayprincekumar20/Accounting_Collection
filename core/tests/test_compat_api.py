from datetime import UTC, date, datetime

from app.domain.compat_rows import conversation_row, escalation_row, promise_row
from app.models import ClientMessage, Escalation, Promise

WHEN = datetime(2026, 12, 3, 1, 2, 3, tzinfo=UTC)


def message(id=7, **kw):
    base = dict(
        client_id="ACME___a@b.co", company_key="acme", channel="sms", direction="in", subject="", body="Hello",
        external_id="x1", occurred_at=WHEN, cycle_start=WHEN, invoice_numbers=[], thread_id="t1", source="live",
    )  # fmt: skip
    return ClientMessage(id=id, **{**base, **kw})


def test_conversation_row_has_the_n8n_shape():
    row = conversation_row(message())
    assert row["turn_id"] == "7" and row["client_id"] == "ACME___a@b.co" and row["client_name"] == "ACME"
    assert row["channel"] == "SMS" and row["direction"] == "INBOUND" and row["message_text"] == "Hello"
    assert row["timestamp"] == "2026-12-03T01:02:03+00:00" and row["thread_id"] == "t1"


def test_outbound_and_email_subject_are_kept():
    row = conversation_row(message(direction="out", channel="email", subject="Re: Invoice", body="Thanks"))
    assert row["direction"] == "OUTBOUND" and row["channel"] == "EMAIL"
    assert row["message_text"] == "Thanks" and row["subject"] == "Re: Invoice"


def test_escalation_and_promise_rows():
    esc = Escalation(id=1, ref="ESC-1", client_id="ACME___a@b.co", company_key="acme", client_name="ACME",
                     channel="email", reason="dispute", summary="s", status="open", created_at=WHEN)  # fmt: skip
    row = escalation_row(esc)
    assert row["client_name"] == "ACME" and row["reason"] == "dispute" and row["status"] == "OPEN"
    assert row["timestamp"] == "2026-12-03T01:02:03+00:00" and row["channel"] == "EMAIL"
    pr = promise_row(Promise(id=2, client_id="ACME___a@b.co", company_key="acme", promise_date=date(2026, 12, 9),
                             reason="promise", channel="sms", status="open", created_at=WHEN))  # fmt: skip
    assert pr["promise_date"] == "2026-12-09" and pr["client_name"] == "ACME" and pr["channel"] == "SMS"
    assert pr["timestamp"] == "2026-12-03T01:02:03+00:00"


def test_endpoint_returns_rows_newest_first_and_rejects_unknown_tables(db, client):
    db.add(message(id=None, external_id="a", occurred_at=WHEN))
    db.add(message(id=None, external_id="b", occurred_at=datetime(2026, 12, 4, tzinfo=UTC), body="Later"))
    db.commit()
    r = client.get("/v1/compat/tables/conversations")
    assert r.status_code == 200
    assert [x["message_text"] for x in r.json()["rows"]] == ["Later", "Hello"]
    assert client.get("/v1/compat/tables/escalations").json() == {"rows": []}
    assert client.get("/v1/compat/tables/promise_history").json() == {"rows": []}
    assert client.get("/v1/compat/tables/message_logs").status_code == 404


def test_endpoint_needs_the_service_key(db, client):
    assert client.get("/v1/compat/tables/conversations", headers={"X-API-Key": "bad"}).status_code in (
        401,
        403,
    )


def test_messages_switch_exists_and_starts_on_n8n(db, client):
    r = client.get("/v1/switches")
    assert {s["key"]: s["mode"] for s in r.json()["items"]}["wave3.messages"] == "n8n"
