"""The latest statement each customer really received: the one attached to a reminder that was sent (Prince, 10 Dec)."""

from datetime import UTC, datetime

from app.models import EngineCycle, ReminderAttempt, ReminderQueue, Statement

H = {"X-API-Key": "test-key", "X-Acting-User": "t"}
T = datetime(2026, 12, 10, 2, 0, tzinfo=UTC)


def st(db, client, key, version):
    s = Statement(client_id=client, company_key=key, client_name=key.title(), version=version, content_hash="h",
                  file_key=f"{key}{version}", size_bytes=1, invoice_numbers=["I"], overdue="1", current="0", total="100",
                  as_of="2026-12-09", confirmed_by="AR", confirmed_at=T, source="approval")  # fmt: skip
    db.add(s)
    db.flush()
    return s


def test_only_a_statement_that_went_out_with_a_sent_reminder_counts(client, db):
    cyc = EngineCycle(start_at=T, end_at=T, status="closed")
    nxt = EngineCycle(start_at=T, end_at=T, status="open")
    db.add_all([cyc, nxt])
    db.flush()
    v1, v2 = st(db, "ACME___a", "acme", 1), st(db, "ACME___a", "acme", 2)
    built_only = st(db, "BETA___b", "beta", 1)
    q1 = ReminderQueue(
        cycle_id=cyc.id, group_key="ACME___a", kind="TEXT", channel="email", status="SENT", statement_id=v1.id
    )
    q2 = ReminderQueue(
        cycle_id=nxt.id,
        group_key="ACME___a",
        kind="TEXT",
        channel="viber",
        status="PENDING",
        statement_id=v2.id,
    )
    q3 = ReminderQueue(cycle_id=cyc.id, group_key="BETA___b", kind="TEXT", channel="email", status="SENT",
                       statement_id=built_only.id)  # fmt: skip
    db.add_all([q1, q2, q3])
    db.flush()
    db.add_all([
        ReminderAttempt(queue_id=q1.id, channel="email", provider="gmail", started_at=T, finished_at=T, outcome="SENT", dry_run=False),
        ReminderAttempt(queue_id=q2.id, channel="viber", provider="telerivet", started_at=T, outcome="FAILED", dry_run=False),
        ReminderAttempt(queue_id=q3.id, channel="email", provider="dryrun", started_at=T, outcome="DRY_RUN", dry_run=True),
    ])  # fmt: skip
    db.commit()
    items = client.get("/v1/statements/received", headers=H).json()["items"]
    assert [(i["client_id"], i["version"], i["channel"]) for i in items] == [("ACME___a", 1, "email")]
    assert items[0]["sent_at"] == T.isoformat()


def test_nothing_sent_means_an_empty_list(client, db):
    assert client.get("/v1/statements/received", headers=H).json() == {"items": []}
