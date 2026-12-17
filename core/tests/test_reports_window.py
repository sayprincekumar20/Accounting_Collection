"""Daily and weekly reports: what happened in a Manila time window, from the core's own tables only."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.models import (
    ApprovalBatch,
    ClientMessage,
    EngineCycle,
    Escalation,
    Invoice,
    Promise,
    ReminderAttempt,
    ReminderEvent,
    ReminderQueue,
)
from app.reports.window import day_window, week_window, window_report

ACME = "ACME FOODS___acct@acme.ph"
TEST = "ZOHO FORM TEST ACCOUNT___t@x.ph"
# Thursday Dec 10 2026, Manila. 09:00 Manila = 01:00 UTC.
D = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)


def seed(db):
    db.add(ApprovalBatch(
        batch_id="b1", approved_at=D - timedelta(hours=2), approved_by="Ana", source="dashboard", client_count=2,
        balance_at_approval=1300, overdue_at_approval=1300, note="",
        clients=[{"client_id": ACME, "client_name": "Acme Foods", "balance": 1000,
                  "invoices": [["INV-1", 600, "O"], ["INV-2", 400, "O"]]},
                 {"client_id": TEST, "client_name": "ZOHO FORM TEST ACCOUNT", "balance": 300,
                  "invoices": [["T-1", 300, "O"]]}],
    ))  # fmt: skip
    cyc = EngineCycle(start_at=datetime(2026, 12, 8, 16, tzinfo=UTC), end_at=datetime(2026, 12, 15, 16, tzinfo=UTC),
                      status="open", built_at=D)  # fmt: skip
    db.add(cyc)
    db.flush()
    snap = {"payer": "Acme Foods"}
    text = ReminderQueue(cycle_id=cyc.id, group_key=ACME, kind="TEXT", channel="sms", status="DELIVERED",
                         invoice_snapshot=snap)  # fmt: skip
    call = ReminderQueue(cycle_id=cyc.id, group_key=ACME, kind="CALL", channel="voice", status="LOCKED",
                         invoice_snapshot=snap)  # fmt: skip
    db.add_all([text, call])
    db.flush()
    db.add_all([
        ReminderAttempt(queue_id=text.id, channel="viber", provider="telerivet", started_at=D, outcome="FAILED", dry_run=False),
        ReminderAttempt(queue_id=text.id, channel="sms", provider="telerivet", started_at=D + timedelta(minutes=1),
                        outcome="SENT", dry_run=False),
        ReminderAttempt(queue_id=text.id, channel="sms", provider="dryrun", started_at=D, outcome="DRY_RUN", dry_run=True),
        ReminderAttempt(queue_id=call.id, channel="voice", provider="vapi", started_at=D + timedelta(hours=4),
                        outcome="ENDED", dry_run=False),
        ReminderEvent(queue_id=text.id, event="FALLBACK", at=D + timedelta(minutes=1)),
        ReminderEvent(queue_id=text.id, event="DELIVERED", at=D + timedelta(minutes=2)),
        ReminderEvent(queue_id=call.id, event="CALL_CONNECTED", at=D + timedelta(hours=4, minutes=3)),
        ClientMessage(client_id=ACME, company_key="acme foods", channel="sms", direction="in", body="will pay",
                      occurred_at=D + timedelta(hours=1), cycle_start=cyc.start_at, source="live"),
        ClientMessage(client_id=ACME, company_key="acme foods", channel="email", direction="in", body="test",
                      occurred_at=D + timedelta(hours=1), cycle_start=cyc.start_at, source="try_reply"),
        Promise(client_id=ACME, company_key="acme foods", promise_date=date(2026, 12, 11), reason="payment_promise",
                channel="sms", status="open", created_at=D + timedelta(hours=1)),
        Promise(client_id=ACME, company_key="acme foods", promise_date=date(2026, 12, 11), reason="payment_promise",
                channel="sms", status="cancelled", created_at=D + timedelta(hours=1)),
        Escalation(ref="r1", client_id=ACME, company_key="acme foods", reason="Dispute", status="open",
                   created_at=D + timedelta(hours=2)),
        # INV-1 paid in full today (Zoho's own date); INV-2 untouched; a NEW invoice INV-9 paid today does not count.
        Invoice(invoice_id="1", invoice_number="INV-1", balance=0, raw={"last_payment_date": "2026-12-10"}),
        Invoice(invoice_id="2", invoice_number="INV-2", balance=400, raw={}),
        Invoice(invoice_id="9", invoice_number="INV-9", balance=0, raw={"last_payment_date": "2026-12-10"}),
    ])  # fmt: skip
    db.commit()


def test_a_day_counts_every_kind_of_event_by_its_own_time(db):
    seed(db)
    start, end = day_window(date(2026, 12, 10))
    s = window_report(db, start, end)["summary"]
    assert s["approvals"] == {"batches": 1, "clients": 2, "invoices": 3, "amount": 1300.0}
    assert s["texts"] == {"sent": 1, "failed": 1, "fallback": 1, "delivered": 1, "by_channel": {"sms": 1}}
    assert s["calls"] == {"placed": 1, "picked_up": 1, "not_reached": 0}
    assert s["replies"] == {"total": 1, "by_channel": {"sms": 1}}
    assert s["promises"] == 1
    assert s["escalations"] == {"opened": 1, "resolved": 0}
    assert s["collected"] == {"amount": 600.0, "invoices": 1}


def test_the_day_lists_actions_in_time_order_and_one_row_per_client(db):
    seed(db)
    r = window_report(db, *day_window(date(2026, 12, 10)))
    times = [a["at"] for a in r["actions"]]
    assert times == sorted(times) and len(r["actions"]) >= 8
    acme = next(c for c in r["clients"] if c["client"] == "Acme Foods")
    assert acme["texts_sent"] == 1 and acme["calls"] == 1 and acme["picked_up"] is True
    assert acme["replies"] == 1 and acme["collected"] == 600.0 and acme["test_account"] is False
    test = next(c for c in r["clients"] if "TEST" in c["client"].upper())
    assert test["test_account"] is True


def test_an_empty_day_is_all_zero(db):
    s = window_report(db, *day_window(date(2026, 12, 1)))["summary"]
    assert s["approvals"]["batches"] == 0 and s["texts"]["sent"] == 0 and s["collected"]["amount"] == 0


def test_the_week_runs_monday_to_sunday_in_manila(db):
    start, end = week_window(date(2026, 12, 10))  # a Thursday
    assert start == datetime(2026, 12, 6, 16, tzinfo=UTC)  # Monday Dec 7 00:00 Manila
    assert end - start == timedelta(days=7)
    seed(db)
    s = window_report(db, start, end)["summary"]
    assert s["texts"]["sent"] == 1 and s["collected"]["amount"] == 600.0
    assert window_report(db, *week_window(date(2026, 12, 3)))["summary"]["texts"]["sent"] == 0


def test_daily_endpoint_answers_for_one_manila_day(db, client):
    seed(db)
    r = client.get("/v1/reports/daily?date=2026-12-10")
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["texts"]["sent"] == 1 and body["start"] == "2026-12-09T16:00:00+00:00"


def test_weekly_endpoint_gives_seven_days_and_last_week(db, client):
    seed(db)
    body = client.get("/v1/reports/weekly?week=2026-12-10").json()
    assert body["week_start"] == "2026-12-07" and body["week_end"] == "2026-12-13"
    assert [d["date"] for d in body["days"]] == [f"2026-12-{n:02d}" for n in range(7, 14)]
    assert body["days"][3]["summary"]["texts"]["sent"] == 1  # Thursday
    assert body["previous"]["texts"]["sent"] == 0
    assert body["summary"]["collected"]["amount"] == 600.0


def test_a_bad_date_is_a_clear_error(client):
    assert client.get("/v1/reports/daily?date=10-12-2026").status_code == 422


def test_weekly_remarks_are_stored_for_the_weeks_monday_and_replaced_on_a_second_save(db, client):
    from sqlalchemy import select

    from app.models import WeeklyRemark

    body = {"rows": [{"client_id": ACME, "invoice_number": "INV-2", "remarks": "PROMISED 12.11.26"}]}
    assert client.post("/v1/reports/weekly/remarks?week=2026-12-10", json=body).json() == {
        "week": "2026-12-07",
        "saved": 1,
    }
    body["rows"][0]["remarks"] = "FOLLOW UP"
    client.post("/v1/reports/weekly/remarks?week=2026-12-07", json=body)
    rows = db.scalars(select(WeeklyRemark)).all()
    assert [(r.week.isoformat(), r.remarks) for r in rows] == [("2026-12-07", "FOLLOW UP")]


def test_a_client_approved_twice_in_the_window_is_one_client(db):
    seed(db)
    db.add(ApprovalBatch(
        batch_id="b2", approved_at=D, approved_by="Ana", source="assistant", client_count=1, balance_at_approval=400,
        overdue_at_approval=400, note="",
        clients=[{"client_id": ACME, "client_name": "Acme Foods", "balance": 400, "invoices": [["INV-2", 400, "O"]]}],
    ))  # fmt: skip
    db.commit()
    a = window_report(db, *day_window(date(2026, 12, 10)))["summary"]["approvals"]
    assert a["batches"] == 2 and a["clients"] == 2  # Acme once, the test account once
    assert a["invoices"] == 3 and a["amount"] == 1300.0  # INV-2 approved twice counts once


def test_manual_contacts_are_counted_apart_from_the_automation(db):
    """Clients -> Contact sends are not the weekly reminders (Prince, 15 Dec): own counts, own action lines."""
    seed(db)
    cyc = db.scalar(select(EngineCycle))
    snap = {"payer": "Acme Foods"}
    text = ReminderQueue(cycle_id=cyc.id, group_key=ACME, kind="TEXT", channel="viber", status="SENT", manual=True,
                         requested_by="Ana", invoice_snapshot=snap)  # fmt: skip
    call = ReminderQueue(cycle_id=cyc.id, group_key=ACME, kind="CALL", channel="voice", status="CALL_NOT_REACHED",
                         manual=True, requested_by="Ana", invoice_snapshot=snap)  # fmt: skip
    db.add_all([text, call])
    db.flush()
    db.add_all([
        ReminderAttempt(queue_id=text.id, channel="viber", provider="telerivet", started_at=D + timedelta(hours=5),
                        outcome="SENT", dry_run=False),
        ReminderAttempt(queue_id=call.id, channel="voice", provider="vapi", started_at=D + timedelta(hours=6),
                        outcome="ENDED", dry_run=False),
        ReminderEvent(queue_id=call.id, event="CALL_NOT_REACHED", at=D + timedelta(hours=6, minutes=1)),
    ])  # fmt: skip
    db.commit()
    start, end = day_window(date(2026, 12, 10))
    out = window_report(db, start, end)
    s = out["summary"]
    assert s["texts"]["sent"] == 1 and s["texts"]["by_channel"] == {"sms": 1}  # the automation's only
    assert s["calls"] == {"placed": 1, "picked_up": 1, "not_reached": 0}
    assert s["manual"] == {"texts": 1, "calls": 1, "failed": 0, "not_reached": 1}
    whats = [a["what"] for a in out["actions"]]
    assert "Manual viber by Ana" in whats and "Manual call by Ana" in whats


def test_message_logs_mark_a_manual_contact_as_manual(db, client):
    seed(db)
    cyc = db.scalar(select(EngineCycle))
    row = ReminderQueue(cycle_id=cyc.id, group_key=ACME, kind="TEXT", channel="sms", status="SENT", manual=True,
                        requested_by="Ana", invoice_snapshot={"payer": "Acme Foods"})  # fmt: skip
    db.add(row)
    db.flush()
    db.add(ReminderAttempt(queue_id=row.id, channel="sms", provider="telerivet", started_at=D, outcome="SENT",
                           dry_run=False))  # fmt: skip
    db.commit()
    logs = client.get("/v1/compat/tables/message_logs").json()["rows"]
    assert {
        r["trigger_source"]
        for r in logs
        if r["log_id"] == str(db.scalars(select(ReminderAttempt)).all()[-1].id)
    } == {"MANUAL"}


def test_approved_amount_and_collected_leave_out_the_invoices_accounting_unticked(db):
    """Makati: 2 open invoices, only one ticked at approval. The week shows the ticked one (Prince, 15 Dec)."""
    db.add(ApprovalBatch(
        batch_id="b2", approved_at=D, approved_by="prince", source="dashboard", client_count=1,
        balance_at_approval=2650, overdue_at_approval=2650, note="",
        clients=[{"client_id": "MAKATI___m@x.ph", "client_name": "Makati", "balance": 2650,
                  "invoices": [["M-1", 1250, "O"], ["M-2", 1400, "O"]], "excluded": ["M-2"]}],
    ))  # fmt: skip
    db.add(Invoice(invoice_id="m2", invoice_number="M-2", balance=0, raw={"last_payment_date": "2026-12-10"}))
    db.commit()
    start, end = day_window(date(2026, 12, 10))
    s = window_report(db, start, end)["summary"]
    assert s["approvals"] == {"batches": 1, "clients": 1, "invoices": 1, "amount": 1250.0}
    assert s["collected"] == {"amount": 0.0, "invoices": 0}  # M-2 was paid, but it was not approved


def test_a_later_approval_that_unticks_an_invoice_takes_it_out_of_the_week(db):
    for n, (at, excluded) in enumerate([(D, []), (D + timedelta(hours=1), ["M-2"])]):
        db.add(ApprovalBatch(
            batch_id=f"b{n}", approved_at=at, approved_by="prince", source="dashboard", client_count=1,
            balance_at_approval=2650, overdue_at_approval=2650, note="",
            clients=[{"client_id": "MAKATI___m@x.ph", "client_name": "Makati", "balance": 2650,
                      "invoices": [["M-1", 1250, "O"], ["M-2", 1400, "O"]], "excluded": excluded}],
        ))  # fmt: skip
    db.commit()
    start, end = day_window(date(2026, 12, 10))
    assert window_report(db, start, end)["summary"]["approvals"]["amount"] == 1250.0


def test_the_test_account_can_be_left_out_of_every_figure(db):
    """The ZOHO FORM TEST ACCOUNT is used for live tests; the Overview and Reports leave it out (Prince, 16 Dec)."""
    seed(db)
    cyc = db.scalar(select(EngineCycle))
    q = ReminderQueue(cycle_id=cyc.id, group_key=TEST, kind="TEXT", channel="viber", status="SENT",
                      invoice_snapshot={"payer": "ZOHO FORM TEST ACCOUNT"})  # fmt: skip
    db.add(q)
    db.flush()
    db.add_all([
        ReminderAttempt(queue_id=q.id, channel="viber", provider="telerivet", started_at=D, outcome="SENT", dry_run=False),
        ClientMessage(client_id=TEST, company_key="zoho form test account", channel="sms", direction="in", body="hi",
                      occurred_at=D, cycle_start=cyc.start_at, source="live"),
        Promise(client_id=TEST, company_key="zoho form test account", promise_date=date(2026, 12, 11),
                reason="payment_promise", channel="sms", status="open", created_at=D),
        Escalation(ref="t1", client_id=TEST, company_key="zoho form test account", reason="Test", status="open",
                   created_at=D),
    ])  # fmt: skip
    db.commit()
    window = day_window(date(2026, 12, 10))
    with_test = window_report(db, *window)["summary"]
    assert (
        with_test["approvals"]["clients"] == 2
        and with_test["texts"]["sent"] == 2
        and with_test["promises"] == 2
    )
    out = window_report(db, *window, include_test=False)
    s = out["summary"]
    assert s["approvals"] == {"batches": 1, "clients": 1, "invoices": 2, "amount": 1000.0}
    assert s["texts"]["sent"] == 1 and s["texts"]["by_channel"] == {"sms": 1}
    assert s["replies"]["total"] == 1 and s["promises"] == 1 and s["escalations"]["opened"] == 1
    assert all(not c["test_account"] for c in out["clients"])


def test_the_report_endpoints_count_the_test_account_like_any_client(db, client):
    """Prince, 17 Dec: the test account counts as a normal client again; include_test=false still leaves it out."""
    seed(db)
    plain = client.get("/v1/reports/daily?date=2026-12-10").json()["summary"]
    without = client.get("/v1/reports/daily?date=2026-12-10&include_test=false").json()["summary"]
    assert plain["approvals"]["clients"] == 2 and without["approvals"]["clients"] == 1
