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
    assert client.get("/v1/compat/tables/nonsense").status_code == 404


def test_endpoint_needs_the_service_key(db, client):
    assert client.get("/v1/compat/tables/conversations", headers={"X-API-Key": "bad"}).status_code in (
        401,
        403,
    )


def test_messages_switch_exists_and_starts_on_n8n(db, client):
    r = client.get("/v1/switches")
    assert {s["key"]: s["mode"] for s in r.json()["items"]}["wave3.messages"] == "n8n"


def test_the_queue_endpoint_gives_this_cycles_rows_in_the_queue_page_shape(db, client):
    from datetime import timedelta

    from app.models import EngineCycle, ReminderQueue

    start = WHEN.replace(hour=0)
    old = EngineCycle(start_at=start - timedelta(days=7), end_at=start, status="closed")
    cur = EngineCycle(start_at=start, end_at=start + timedelta(days=7), status="open")
    db.add_all([old, cur])
    db.flush()
    snap = {
        "payer": "ACME", "person": "Ana", "total": 300.5,
        "invoices": [{"number": "1002", "due_date": "2026-11-09"}, {"number": "1001", "due_date": "2026-11-02"}],
    }  # fmt: skip
    db.add_all(
        [
            ReminderQueue(cycle_id=old.id, group_key="OLD", kind="TEXT", channel="sms", status="SENT"),
            ReminderQueue(
                cycle_id=cur.id,
                group_key="ACME___a@b.co",
                kind="TEXT",
                channel="email",
                status="PENDING",
                invoice_snapshot=snap,
                overdue_total=100,
                priority=1,
                shadow=False,
            ),  # fmt: skip
            ReminderQueue(
                cycle_id=cur.id,
                group_key="NOAPP",
                kind="TEXT",
                channel="sms",
                status="WAITING_APPROVAL",
                parent_key="noapp",
                reason="no approval for this cycle",
                priority=2,
            ),  # fmt: skip
        ]
    )
    db.commit()
    rows = client.get("/v1/compat/queue", headers={"X-API-Key": "test-key"}).json()["queue"]
    assert [r["client_id"] for r in rows] == [
        "ACME___a@b.co",
        "NOAPP",
    ]  # only the current cycle, in priority order
    first = rows[0]
    assert (
        first["client_name"] == "ACME"
        and first["contact_person"] == "Ana"
        and first["preferred_channel"] == "EMAIL"
    )
    assert first["queue_status"] == "PENDING" and first["collection_amount"] == 300.5
    assert first["due_date"] == "2026-11-02" and first["invoice_numbers"] == "1002, 1001"
    assert first["created_date"].startswith("2026-12-03") and first["sent_date"] == ""
    assert rows[1]["client_name"] == "noapp" and rows[1]["queue_status"] == "WAITING_APPROVAL"


def test_the_counters_endpoint_gives_real_sends_per_channel_and_day_with_the_daily_limit(db, client):
    from app.models import EngineCounter

    db.add_all(
        [
            EngineCounter(day=date(2026, 12, 9), channel="sms", shadow=False, count=12),
            EngineCounter(
                day=date(2026, 12, 9), channel="sms", shadow=True, count=99
            ),  # a shadow count is not a send
            EngineCounter(day=date(2026, 12, 8), channel="voice", shadow=False, count=3),
        ]
    )
    db.commit()
    body = client.get("/v1/compat/counters", headers={"X-API-Key": "test-key"}).json()
    assert body["daily_limit"] == 100  # the limit is known even for a channel with no send yet today
    rows = body["counters"]
    assert [(r["channel"], r["date"], r["sent_count"], r["daily_limit"]) for r in rows] == [
        ("sms", "2026-12-09", 12, 100),
        ("voice", "2026-12-08", 3, 100),
    ]


def _cycle_with_rows(db):
    from datetime import timedelta

    from app.models import EngineCycle, ReminderAttempt, ReminderQueue

    start = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)  # Wednesday 00:00 Manila
    cur = EngineCycle(start_at=start, end_at=start + timedelta(days=7), status="open", built_at=start)
    db.add(cur)
    db.flush()
    snap = {"payer": "ACME", "total": 500.0, "overdue_total": 400.0}
    text = ReminderQueue(cycle_id=cur.id, group_key="ACME___a@b.co", old_client_id="ACME___old", kind="TEXT",
                         channel="sms", status="SENT", invoice_snapshot=snap, overdue_total=400)  # fmt: skip
    call = ReminderQueue(cycle_id=cur.id, group_key="ACME___a@b.co", old_client_id="ACME___old", kind="CALL",
                         channel="voice", status="CALLING", invoice_snapshot=snap, overdue_total=400)  # fmt: skip
    wait = ReminderQueue(cycle_id=cur.id, group_key="NOAPP", kind="TEXT", channel="sms",
                         status="WAITING_APPROVAL", invoice_snapshot={})  # fmt: skip
    skip = ReminderQueue(cycle_id=cur.id, group_key="NOMOBILE", kind="TEXT", channel="sms",
                         status="SKIPPED", reason_code="NO_CONTACT", invoice_snapshot={"total": 50.0})  # fmt: skip
    db.add_all([text, call, wait, skip])
    db.flush()
    t = WHEN
    db.add_all(
        [
            ReminderAttempt(queue_id=text.id, channel="sms", provider="telerivet", started_at=t, finished_at=t,
                            outcome="SENT", provider_message_id="m1", message_text="Hi", dry_run=False),
            ReminderAttempt(queue_id=text.id, channel="sms", provider="dryrun", started_at=t, finished_at=t,
                            outcome="DRY_RUN", dry_run=True),
            ReminderAttempt(queue_id=call.id, channel="voice", provider="vapi", started_at=t, finished_at=t,
                            outcome="FAILED", error_code="NO_SLOT", error_text="busy", dry_run=False),
            ReminderAttempt(queue_id=call.id, channel="voice", provider="vapi",
                            started_at=t + timedelta(hours=2), finished_at=t + timedelta(hours=2),
                            outcome="ENDED", provider_message_id="c2", dry_run=False),
        ]
    )  # fmt: skip
    db.commit()


def test_message_logs_come_from_real_attempts_in_the_old_log_shape(db, client):
    _cycle_with_rows(db)
    rows = client.get("/v1/compat/tables/message_logs").json()["rows"]
    got = sorted((r["channel"], r["event_type"], r["trigger_source"]) for r in rows)
    assert got == [
        ("SMS", "SEND_SUCCESS", "ENGINE"),
        ("VOICE", "CALL_FAILED", "ENGINE"),
        ("VOICE", "CALL_INITIATED", "RETRY"),
    ]
    sms = next(r for r in rows if r["channel"] == "SMS")
    assert sms["client_id"] == "ACME___old" and sms["timestamp"] == "2026-12-03T01:02:03+00:00"
    failed = next(r for r in rows if r["event_type"] == "CALL_FAILED")
    assert failed["error_message"] == "busy"


def test_daily_run_logs_summarise_each_cycle_from_its_queue(db, client):
    _cycle_with_rows(db)
    runs = client.get("/v1/compat/tables/daily_run_logs").json()["rows"]
    assert len(runs) == 1
    r = runs[0]
    assert r["run_date"] == "2026-12-03" and r["total_processed"] == 3
    assert (
        r["sms_queued"] == 1 and r["voice_queued"] == 1 and r["email_queued"] == 0 and r["viber_queued"] == 0
    )
    assert r["no_contact_count"] == 1 and r["no_contact_amount"] == 50.0
    assert r["total_outstanding"] == 550.0


def test_call_reports_are_empty_because_the_core_does_not_build_sheets(db, client):
    assert client.get("/v1/compat/tables/call_reports").json() == {"rows": []}


def test_old_n8n_history_is_served_beside_the_engine_rows(db, client):
    from app.models import N8nRow

    db.add(N8nRow(table_name="message_logs", row_key="1", data={"log_id": "old-1", "channel": "SMS",
        "event_type": "SEND_SUCCESS", "timestamp": "2026-11-20T02:00:00Z"}))  # fmt: skip
    db.add(
        N8nRow(
            table_name="call_reports",
            row_key="1",
            data={"report_id": "r1", "timestamp": "2026-11-20T03:00:00Z"},
        )
    )
    db.add(N8nRow(table_name="daily_run_logs", row_key="1", data={"run_date": "2026-11-18"}))
    db.commit()
    assert [r["log_id"] for r in client.get("/v1/compat/tables/message_logs").json()["rows"]] == ["old-1"]
    assert [r["report_id"] for r in client.get("/v1/compat/tables/call_reports").json()["rows"]] == ["r1"]
    assert [r["run_date"] for r in client.get("/v1/compat/tables/daily_run_logs").json()["rows"]] == [
        "2026-11-18"
    ]


def test_approval_batches_come_from_the_core_in_the_old_row_shape(db, client):
    import json
    from datetime import UTC, datetime

    from app.models import ApprovalBatch

    db.add(ApprovalBatch(
        batch_id="b1", approved_at=datetime(2026, 12, 1, 6, 21, tzinfo=UTC), approved_by="Prince", source="dashboard",
        client_count=1, balance_at_approval=311.12, overdue_at_approval=311.12, note="",
        clients=[{"client_id": "ACME___x", "client_name": "ACME", "balance": 311.12, "overdue": 311.12,
                  "invoices": [["INV-1", 300, "O"]]}],
    ))  # fmt: skip
    db.commit()
    rows = client.get("/v1/compat/tables/approval_batches").json()["rows"]
    assert len(rows) == 1
    r = rows[0]
    assert r["batch_id"] == "b1" and r["approved_by"] == "Prince"
    assert r["approved_at"] == "2026-12-01T06:21:00+00:00"
    assert r["balance_at_approval"] == 311.12
    assert json.loads(r["clients_json"])[0]["invoices"] == [["INV-1", 300, "O"]]


def test_weekly_remarks_come_from_the_core(db, client):
    from datetime import date

    from app.models import WeeklyRemark

    db.add(
        WeeklyRemark(
            client_id="ACME___x", invoice_number="INV-1", week=date(2026, 11, 30), remarks="PROMISED 12.04.26"
        )
    )
    db.commit()
    assert client.get("/v1/compat/tables/weekly_remarks").json()["rows"] == [
        {
            "client_id": "ACME___x",
            "invoice_number": "INV-1",
            "as_of": "2026-11-30",
            "remarks": "PROMISED 12.04.26",
        }
    ]


def test_queue_rows_show_the_fallback_next_in_line_and_the_one_in_use(db, client):
    from datetime import timedelta

    from app.models import EngineCycle, ReminderAttempt, ReminderQueue

    start = WHEN.replace(hour=0)
    cur = EngineCycle(start_at=start, end_at=start + timedelta(days=7), status="open")
    db.add(cur)
    db.flush()
    fresh = ReminderQueue(cycle_id=cur.id, group_key="A", kind="TEXT", channel="viber", status="PENDING",
                          contact_number="09171234567", priority=1)  # fmt: skip
    moved = ReminderQueue(cycle_id=cur.id, group_key="B", kind="TEXT", channel="whatsapp", status="SENT",
                          contact_number="09171234567", priority=2)  # fmt: skip
    nomobile = ReminderQueue(cycle_id=cur.id, group_key="C", kind="TEXT", channel="viber", status="PENDING",
                             contact_number="", priority=3)  # fmt: skip
    call = ReminderQueue(cycle_id=cur.id, group_key="A", kind="CALL", channel="voice", status="PENDING",
                         contact_number="09171234567", priority=4)  # fmt: skip
    db.add_all([fresh, moved, nomobile, call])
    db.flush()
    db.add(ReminderAttempt(queue_id=moved.id, channel="viber", provider="telerivet", started_at=WHEN,
                           outcome="FAILED", dry_run=False))  # fmt: skip
    db.commit()
    rows = {
        (r["client_id"], r["kind"]): r
        for r in client.get("/v1/compat/queue", headers={"X-API-Key": "test-key"}).json()["queue"]
    }
    a = rows[("A", "TEXT")]
    assert (a["preferred_channel"], a["fallback_channel"], a["fallback_status"]) == (
        "VIBER",
        "WHATSAPP",
        "STANDBY",
    )
    b = rows[("B", "TEXT")]
    assert (b["preferred_channel"], b["fallback_channel"], b["fallback_status"]) == (
        "VIBER",
        "WHATSAPP",
        "SENT",
    )
    c = rows[("C", "TEXT")]
    assert (c["fallback_channel"], c["fallback_status"]) == ("", "")  # no mobile number: no fallback
    v = rows[("A", "CALL")]
    assert (v["preferred_channel"], v["fallback_channel"]) == ("VOICE", "")


def test_promise_rows_carry_their_status():
    pr = promise_row(Promise(id=3, client_id="ACME___a@b.co", company_key="acme", promise_date=date(2026, 12, 24),
                             reason="investigation_hold", channel="email", status="cancelled", created_at=WHEN))  # fmt: skip
    assert pr["status"] == "cancelled" and pr["reason"] == "investigation_hold"


def test_email_bounces_come_from_the_backend_with_the_client_they_belong_to(db, client, monkeypatch):
    from app.api import compat
    from app.models import EmailBounce

    db.add(EmailBounce(message_id="g1", address="Ap@Acme.ph", reason_code="NO_MAILBOX", reason="No such mailbox",
                       bounced_at=datetime(2026, 12, 10, 1, tzinfo=UTC)))  # fmt: skip
    db.add(EmailBounce(message_id="g2", address="nobody@x.ph", reason_code="NO_MAILBOX", reason="gone",
                       bounced_at=datetime(2026, 12, 10, 2, tzinfo=UTC)))  # fmt: skip
    db.commit()
    monkeypatch.setattr(compat, "build_clients", lambda s, cfg, day: [
        {"client_id": "ACME___ap@acme.ph", "email": "ap@acme.ph; boss@acme.ph"}])  # fmt: skip
    rows = client.get("/v1/compat/tables/email_bounces").json()["rows"]
    assert rows == [
        {"client_id": "ACME___ap@acme.ph", "address": "ap@acme.ph", "reason": "No such mailbox",
         "bounced_at": "2026-12-10T01:00:00+00:00"},
    ]  # fmt: skip


def test_a_queue_row_carries_the_client_id_the_clients_list_uses(db, client):
    """The queue groups by payer + mobile, the Clients list by parent + email: the row must carry both ids."""
    from datetime import timedelta

    from app.models import EngineCycle, ReminderQueue

    start = WHEN.replace(hour=0)
    cur = EngineCycle(start_at=start, end_at=start + timedelta(days=7), status="open")
    db.add(cur)
    db.flush()
    db.add(
        ReminderQueue(
            cycle_id=cur.id, group_key="ACME___639171234567", old_client_id="ACME___a@b.co", kind="TEXT",
            channel="sms", status="SENT", priority=1, shadow=False,
        )
    )  # fmt: skip
    db.commit()
    row = client.get("/v1/compat/queue", headers={"X-API-Key": "test-key"}).json()["queue"][0]
    assert row["client_id"] == "ACME___639171234567" and row["old_client_id"] == "ACME___a@b.co"
