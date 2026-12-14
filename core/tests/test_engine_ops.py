"""Slice 6: alerts, Friday close-out, health checks, bounces, promise recheck, silence watch, weekly report."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.config import Settings
from app.engine import scheduler
from app.engine.alerts import raise_alert, resolve_missing
from app.engine.bounces import parse_bounce, poll_bounces, record_bounce
from app.engine.closeout import close_cycle, closeout_message
from app.engine.followup import detect_silence
from app.engine.health import run_checks
from app.engine.promises import recheck_promises
from app.engine.weekly import weekly_rows
from app.models import (
    ClientMessage,
    CrmContact,
    EmailBounce,
    EngineAlert,
    EngineCycle,
    EngineRun,
    EngineSchedule,
    FeatureSwitch,
    Promise,
    ReminderAttempt,
    ReminderEvent,
    ReminderQueue,
)
from tests.test_engine_queue_api import H, seed

MNL = ZoneInfo("Asia/Manila")
FRI_1915 = datetime(2026, 12, 11, 19, 15, tzinfo=MNL).astimezone(UTC)
S = Settings()


def alerts(db, status="open"):
    db.expire_all()
    return db.scalars(select(EngineAlert).where(EngineAlert.status == status).order_by(EngineAlert.key)).all()


def cycle(db):
    c = db.scalar(select(EngineCycle)) or EngineCycle(
        start_at=datetime(2026, 12, 8, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 15, 16, tzinfo=UTC),
        status="open",
    )
    db.add(c)
    db.flush()
    return c


def row(db, n, kind="TEXT", status="SENT", shadow=False, **kw):
    c = cycle(db)
    r = ReminderQueue(
        cycle_id=c.id, group_key=f"G{n}", parent_key=f"group {n}", kind=kind,
        channel="voice" if kind == "CALL" else "sms", status=status, shadow=shadow,
        invoice_snapshot={"payer": f"Group {n}", "invoices": [{"number": f"INV-{n}", "balance": 1000.0, "due_date": "2026-11-01", "customer_name": f"Branch {n}", "overdue": True}], "total": 1000.0},
        **kw,
    )  # fmt: skip
    db.add(r)
    db.flush()
    return r


def set_mode(db, mode):
    db.get(FeatureSwitch, "wave4.reminders").mode = mode
    db.commit()


# ---- alerts ----------------------------------------------------------------------------------------------------


def test_the_same_alert_is_one_row_that_counts_occurrences(db):
    for _ in range(2):
        raise_alert(db, key="k1", severity="warning", category="health", title="T", detail="d")
    db.commit()
    (a,) = alerts(db)
    assert a.occurrences == 2 and a.status == "open"


def test_an_alert_whose_cause_is_gone_resolves_and_reopens_if_it_returns(db):
    raise_alert(db, key="k1", severity="warning", category="health", title="T")
    raise_alert(db, key="k2", severity="warning", category="health", title="T2")
    raise_alert(db, key="other", severity="info", category="close_out", title="X")
    db.commit()
    assert resolve_missing(db, "health", {"k2"}) == 1
    db.commit()
    assert [a.key for a in alerts(db)] == ["k2", "other"]  # other category untouched
    assert alerts(db, "resolved")[0].resolved_at is not None
    raise_alert(db, key="k1", severity="warning", category="health", title="T")
    db.commit()
    assert {a.key for a in alerts(db)} == {"k1", "k2", "other"}


# ---- close-out -------------------------------------------------------------------------------------------------


def test_close_out_lists_everyone_not_reached_and_nothing_is_retried_after(db):
    row(db, 1, status="WAITING_QUOTA")
    row(db, 2, status="PENDING")
    row(db, 3, status="FAILED")
    row(db, 4, status="SENT")
    row(db, 5, kind="CALL", status="PENDING")
    row(db, 6, kind="CALL", status="CALL_NOT_REACHED")
    row(db, 7, kind="CALL", status="DONE")
    db.commit()
    out = close_cycle(db, FRI_1915)
    assert out["total"] == 5 and out["text_unsent"] == 2 and out["text_failed"] == 1
    assert out["not_called"] == 1 and out["not_reached"] == 1
    status = {r.group_key: r.status for r in db.scalars(select(ReminderQueue))}
    assert status["G1"] == status["G2"] == status["G5"] == "EXPIRED"
    assert status["G4"] == "SENT" and status["G6"] == "CALL_NOT_REACHED"
    (a,) = alerts(db)
    assert a.category == "close_out" and a.severity == "warning" and "5 item(s)" in a.title
    assert "Group 1" in a.detail and "Group 5" in a.detail
    assert db.scalar(select(EngineCycle)).closed_at is not None
    expired = db.scalars(select(ReminderEvent).where(ReminderEvent.reason_code == "CYCLE_CLOSED")).all()
    assert len(expired) == 3


def test_close_out_with_everyone_reached_says_complete(db):
    row(db, 1, status="SENT")
    row(db, 2, kind="CALL", status="DONE")
    db.commit()
    out = close_cycle(db, FRI_1915)
    assert out["total"] == 0
    (a,) = alerts(db)
    assert a.severity == "info" and "COMPLETE" in a.title.upper()


def test_close_out_runs_once_per_cycle(db):
    row(db, 1, status="PENDING")
    db.commit()
    close_cycle(db, FRI_1915)
    assert close_cycle(db, FRI_1915 + timedelta(minutes=5)) == {"skipped": "no open cycle"}
    assert len(alerts(db)) == 1


def test_close_out_message_caps_each_list_at_twenty():
    names = [f"Client {i}" for i in range(25)]
    msg = closeout_message({"text_unsent": names, "text_failed": [], "not_called": [], "not_reached": []})
    assert "(25)" in msg and "Client 19" in msg and "Client 20" not in msg and "and 5 more" in msg


# ---- health ----------------------------------------------------------------------------------------------------

NOON = datetime(2026, 12, 9, 12, 0, tzinfo=MNL).astimezone(UTC)


def attempt(db, q, outcome="FAILED", text=None, when=None, dry=False, channel="viber"):
    db.add(
        ReminderAttempt(
            queue_id=q.id, channel=channel, provider="p", outcome=outcome, error_text=text, dry_run=dry,
            started_at=when or NOON - timedelta(hours=1),
        )
    )  # fmt: skip


def test_many_failed_sends_and_empty_viber_credit_are_flagged_and_clear_themselves(db):
    q = row(db, 1, status="FAILED")
    for _ in range(5):
        attempt(db, q, text="boom")
    attempt(db, q, text="Insufficient funds")
    db.commit()
    run_checks(db, NOON)
    keys = {a.key: a.severity for a in alerts(db)}
    assert keys["send_failures"] == "warning" and keys["viber_credit"] == "urgent"
    db.query(ReminderAttempt).delete()
    db.commit()
    run_checks(db, NOON)
    assert alerts(db) == []


def test_dry_run_failures_and_old_failures_do_not_count(db):
    q = row(db, 1)
    for _ in range(6):
        attempt(db, q, dry=True)
    for _ in range(6):
        attempt(db, q, when=NOON - timedelta(hours=30))
    db.commit()
    run_checks(db, NOON)
    assert alerts(db) == []


def test_a_job_that_keeps_failing_and_stuck_rows_are_flagged(db):
    for i in range(2):
        db.add(
            EngineRun(
                job="voice_pump", started_at=NOON - timedelta(minutes=10 * i + 5), ok=False, error="boom"
            )
        )
    row(db, 1, status="PROCESSING", claimed_at=NOON - timedelta(minutes=45))
    row(db, 2, status="WAITING_QUOTA")
    db.commit()
    run_checks(db, NOON)
    keys = {a.key: a.severity for a in alerts(db)}
    assert keys["job_failing:voice_pump"] == "urgent"
    assert "stuck_processing" in keys and "waiting_quota" not in keys  # same-day quota waiters are normal


def test_quota_waiters_from_an_earlier_day_are_flagged(db):
    r = row(db, 1, status="WAITING_QUOTA")
    r.cycle_id = cycle(db).id
    db.add(
        ReminderEvent(
            queue_id=r.id, event="STATUS_CHANGED", reason_code="WAITING_QUOTA", at=NOON - timedelta(days=1)
        )
    )
    db.commit()
    run_checks(db, NOON)
    assert "waiting_quota" in {a.key for a in alerts(db)}


def test_kill_switch_on_is_shown_as_info(db):
    from sqlalchemy import text

    db.execute(text("update engine_controls set value='{\"on\": true}'::jsonb where key='kill_all'"))
    db.commit()
    run_checks(db, NOON)
    (a,) = alerts(db)
    assert a.key == "kill_switch" and a.severity == "info"


def test_an_unreadable_provider_probe_is_a_warning_not_a_crash(db):
    def probe(_now):
        raise RuntimeError("telerivet 500")

    run_checks(db, NOON, probes=[("sms_gateway", probe)])
    (a,) = alerts(db)
    assert a.category == "health" and "sms_gateway" in a.key and a.severity == "warning"


# ---- bounces ---------------------------------------------------------------------------------------------------


def test_parse_bounce_finds_the_failed_address_and_the_reason():
    snip = "Address not found. Your message wasn't delivered to pearl@famous.ph because the address couldn't be found."
    p = parse_bounce(
        message_id="m1",
        subject="Delivery Status Notification (Failure)",
        snippet=snip,
        internal_ms=1765000000000,
    )
    assert p["address"] == "pearl@famous.ph" and p["reason_code"] == "not_found"


def test_temporary_internal_and_addressless_bounces_are_ignored():
    assert (
        parse_bounce(
            message_id="m", subject="s", snippet="Delayed: will try again later to a@b.ph", internal_ms=1
        )
        is None
    )
    assert (
        parse_bounce(message_id="m", subject="s", snippet="user unknown ar@rareglobalfood.com", internal_ms=1)
        is None
    )
    assert parse_bounce(message_id="m", subject="s", snippet="no address in here", internal_ms=1) is None


def test_a_bounce_is_recorded_once_and_matched_to_the_contact(db):
    seed(db)
    p = parse_bounce(
        message_id="m1", subject="Failure", snippet="user unknown a@f.ph", internal_ms=1765000000000
    )
    assert record_bounce(db, p) is True and record_bounce(db, p) is False
    db.commit()
    b = db.scalar(select(EmailBounce))
    assert b.address == "a@f.ph" and b.contact_id == "k1"


class FakeMail:
    def __init__(self, items):
        self.items, self.asked = items, []

    def configured(self):
        return True

    def bounce_messages(self, since_days):
        self.asked.append(since_days)
        return self.items


def test_polling_records_new_bounces_and_skips_when_gmail_is_not_set_up(db):
    items = [
        {"id": "m1", "subject": "Failure", "snippet": "user unknown a@f.ph", "internal_ms": 1765000000000}
    ]
    assert poll_bounces(db, FakeMail(items)) == {"seen": 1, "recorded": 1, "fell_back": 0}
    assert poll_bounces(db, FakeMail(items)) == {"seen": 1, "recorded": 0, "fell_back": 0}

    class Off(FakeMail):
        def configured(self):
            return False

    assert poll_bounces(db, Off([])) == {"skipped": "gmail not configured"}


def test_a_bounced_address_is_not_used_and_the_group_goes_to_contacts_to_fix(client, db):
    seed(db)
    c = db.get(CrmContact, "k1")
    c.mobile = ""
    db.add(
        EmailBounce(
            message_id="m1",
            address="a@f.ph",
            reason_code="not_found",
            reason="x",
            bounced_at=datetime.now(UTC),
        )
    )
    db.commit()
    r = client.get("/v1/engine/contacts-to-fix", headers=H).json()
    assert any(i["code"] == "BOUNCED" and "a@f.ph" in i["detail"] for i in r["items"])
    set_mode(db, "shadow")
    client.post("/v1/engine/cycles/build", headers=H, json={"dry_run": False})
    texts = db.scalars(select(ReminderQueue).where(ReminderQueue.kind == "TEXT")).all()
    assert all(t.channel is None for t in texts)


# ---- promises --------------------------------------------------------------------------------------------------


def promise(db, key, day, status="open"):
    p = Promise(
        client_id=f"{key.upper()}___x", company_key=key, promise_date=day, reason="PROMISE", status=status
    )
    db.add(p)
    db.commit()
    return p


def test_a_passed_promise_with_the_invoice_still_open_is_broken_and_flagged(db):
    seed(db)
    p = promise(db, "famous group", date(2026, 12, 8))
    out = recheck_promises(db, S, datetime(2026, 12, 9, 9, 0, tzinfo=MNL).astimezone(UTC))
    assert out == {"checked": 1, "broken": 1, "kept": 0}
    db.expire_all()
    assert db.get(Promise, p.id).status == "broken"
    (a,) = alerts(db)
    assert a.category == "promise" and "Famous Group".lower() in a.title.lower() and "1,000.00" in a.detail


def test_a_passed_promise_with_nothing_open_is_kept_and_a_future_one_is_left_alone(db):
    seed(db)
    paid = promise(db, "nobody owes", date(2026, 12, 8))
    future = promise(db, "famous group", date(2026, 12, 20))
    out = recheck_promises(db, S, datetime(2026, 12, 9, 9, 0, tzinfo=MNL).astimezone(UTC))
    assert out == {"checked": 1, "broken": 0, "kept": 1}
    db.expire_all()
    assert db.get(Promise, paid.id).status == "kept" and db.get(Promise, future.id).status == "open"
    assert alerts(db) == []


# ---- silence watch ---------------------------------------------------------------------------------------------

NOW = datetime(2026, 12, 12, 11, 0, tzinfo=MNL).astimezone(UTC)


def test_a_text_nobody_answered_for_three_then_six_days_becomes_a_to_do(db):
    a = row(db, 1, status="SENT", sent_at=NOW - timedelta(days=3, hours=1))
    b = row(db, 2, status="DELIVERED", sent_at=NOW - timedelta(days=7))
    row(db, 3, status="SENT", sent_at=NOW - timedelta(days=1))
    db.commit()
    out = detect_silence(db, NOW)
    assert out == {"followup": 1, "silent": 1}
    sev = {x.key: x.severity for x in alerts(db)}
    assert sev[f"followup:{a.id}"] == "warning" and sev[f"followup:{b.id}"] == "urgent"


def test_a_reply_a_promise_or_a_shadow_row_is_not_silence(db):
    replied = row(db, 1, status="SENT", sent_at=NOW - timedelta(days=4))
    row(db, 2, status="SENT", sent_at=NOW - timedelta(days=4))
    row(db, 3, status="SENT", sent_at=NOW - timedelta(days=4), shadow=True)
    db.add(
        ClientMessage(
            client_id="x",
            company_key="group 1",
            channel="email",
            direction="in",
            occurred_at=NOW - timedelta(days=2),
            cycle_start=NOW,
        )
    )
    db.add(
        Promise(
            client_id="y",
            company_key="group 2",
            promise_date=date(2026, 12, 20),
            reason="PROMISE",
            status="open",
        )
    )
    db.commit()
    assert detect_silence(db, NOW) == {"followup": 0, "silent": 0}
    assert replied.id and alerts(db) == []


def test_a_follow_up_to_do_clears_when_the_client_answers(db):
    row(db, 1, status="SENT", sent_at=NOW - timedelta(days=4))
    db.commit()
    detect_silence(db, NOW)
    assert len(alerts(db)) == 1
    db.add(
        ClientMessage(
            client_id="x",
            company_key="group 1",
            channel="sms",
            direction="in",
            occurred_at=NOW,
            cycle_start=NOW,
        )
    )
    db.commit()
    detect_silence(db, NOW)
    assert alerts(db) == []


# ---- weekly report ---------------------------------------------------------------------------------------------


def test_the_weekly_report_has_one_line_per_invoice_with_aging_and_outcomes(db):
    t = row(db, 1, status="SENT", sent_at=NOW - timedelta(days=2))
    row(db, 1, kind="CALL", status="CALL_NOT_REACHED", reason="no answer")
    db.add(
        Promise(
            client_id="y",
            company_key="group 1",
            promise_date=date(2026, 12, 20),
            reason="PROMISE",
            status="open",
        )
    )
    db.commit()
    rows = weekly_rows(db, t.cycle_id, today=date(2026, 12, 11))
    (r,) = rows
    assert r["Payer"] == "Group 1" and r["Branch"] == "Branch 1" and r["Invoice"] == "INV-1"
    assert r["Days overdue"] == 40 and r["Aging"] == "31-60" and r["Open balance"] == 1000.0
    assert r["Text"].startswith("SENT") and r["Call"].startswith("CALL_NOT_REACHED")
    assert r["Promise date"] == "2026-12-20" and "40 day" in r["Explanation"]


def test_the_weekly_report_endpoint_gives_json_and_csv(client, db):
    t = row(db, 1, status="SENT", sent_at=NOW)
    db.commit()
    j = client.get(f"/v1/engine/reports/weekly?cycle_id={t.cycle_id}", headers=H)
    assert j.status_code == 200 and j.json()["rows"][0]["Invoice"] == "INV-1"
    c = client.get(f"/v1/engine/reports/weekly.csv?cycle_id={t.cycle_id}", headers=H)
    assert c.status_code == 200 and c.text.splitlines()[0].startswith("Payer,") and "INV-1" in c.text
    assert client.get("/v1/engine/reports/weekly?cycle_id=9999", headers=H).status_code == 404


# ---- API and scheduler wiring ----------------------------------------------------------------------------------


def test_alerts_can_be_listed_and_dismissed_from_the_dashboard(client, db):
    raise_alert(db, key="followup:1", severity="warning", category="followup", title="T")
    db.commit()
    r = client.get("/v1/engine/alerts", headers=H).json()
    assert [a["key"] for a in r["items"]] == ["followup:1"]
    aid = r["items"][0]["id"]
    assert client.post(f"/v1/engine/alerts/{aid}/resolve", headers=H, json={}).status_code == 200
    assert client.get("/v1/engine/alerts", headers=H).json()["items"] == []
    done = client.get("/v1/engine/alerts?status=resolved", headers=H).json()["items"]
    assert done[0]["resolved_at"]  # the assistant's home card shows when a problem was resolved
    assert client.post("/v1/engine/alerts/999/resolve", headers=H, json={}).status_code == 404


def test_the_new_jobs_are_registered_and_start_switched_off(db):
    jobs = {"close_out", "health_check", "bounce_watch", "promise_recheck", "silence_watch", "weekly_report"}
    assert jobs <= set(scheduler.JOBS)
    scheduler.tick(db, datetime(2026, 12, 9, 5, 0, tzinfo=UTC))
    db.expire_all()
    seeded = {r.job: r.enabled for r in db.scalars(select(EngineSchedule))}
    assert all(seeded[j] is False for j in jobs)


def test_the_jobs_do_nothing_while_the_engine_is_still_on_n8n(db):
    row(db, 1, status="PENDING")
    db.commit()
    for name in (
        "close_out",
        "health_check",
        "promise_recheck",
        "silence_watch",
        "weekly_report",
        "bounce_watch",
    ):
        assert scheduler.JOBS[name](db) == {"skipped": "mode n8n"}
    assert db.scalar(select(ReminderQueue)).status == "PENDING" and alerts(db) == []


def test_a_promise_dated_today_still_pauses_reminders_so_it_is_not_rechecked_yet(db):
    seed(db)
    p = promise(db, "famous group", date(2026, 12, 9))
    out = recheck_promises(db, S, datetime(2026, 12, 9, 9, 0, tzinfo=MNL).astimezone(UTC))
    assert out["checked"] == 0
    db.expire_all()
    assert db.get(Promise, p.id).status == "open"


def test_a_to_do_a_person_dismissed_does_not_come_back_the_next_day(db):
    r = row(db, 1, status="SENT", sent_at=NOW - timedelta(days=4))
    db.commit()
    detect_silence(db, NOW)
    (a,) = alerts(db)
    a.status, a.resolved_by = "resolved", "Prince"
    db.commit()
    detect_silence(db, NOW + timedelta(days=1))
    assert alerts(db) == [] and r.id


def _counting_probe(result):
    calls = []

    def probe(now):
        calls.append(now)
        return list(result)

    return calls, probe


def test_a_daily_check_runs_once_per_manila_day(db):
    """The OpenAI key check runs once a day; the other checks still run every time."""
    calls, probe = _counting_probe([])
    other_calls, other = _counting_probe([])
    probes = [("OpenAI", probe), ("Gmail", other)]
    run_checks(db, NOON, probes, daily={"OpenAI"})
    run_checks(db, NOON + timedelta(minutes=30), probes, daily={"OpenAI"})
    run_checks(db, NOON + timedelta(hours=5), probes, daily={"OpenAI"})
    assert len(calls) == 1 and len(other_calls) == 3
    run_checks(db, NOON + timedelta(days=1), probes, daily={"OpenAI"})
    assert len(calls) == 2


def test_a_daily_alert_stays_open_between_its_daily_checks(db):
    found = [{"key": "probe:openai_key", "severity": "urgent", "title": "OpenAI: key not accepted", "detail": "", "affected": "", "fix": ""}]  # fmt: skip
    calls, probe = _counting_probe(found)
    run_checks(db, NOON, [("OpenAI", probe)], daily={"OpenAI"})
    run_checks(db, NOON + timedelta(minutes=30), [("OpenAI", probe)], daily={"OpenAI"})
    assert len(calls) == 1
    assert [a.key for a in alerts(db)] == [
        "probe:openai_key"
    ]  # not cleared just because it was not re-checked
    found.clear()  # fixed: the next day's check clears it
    run_checks(db, NOON + timedelta(days=1), [("OpenAI", probe)], daily={"OpenAI"})
    assert alerts(db) == []


def test_the_health_job_checks_only_the_sms_phone_every_run(db, monkeypatch):
    from app.engine import jobs
    from app.engine.health import INTERNAL_CHECKS

    seen = {}
    names = ["Telerivet SMS phone", "Twilio WhatsApp", "Vapi", "Gmail", "OpenAI"]
    monkeypatch.setattr(jobs, "_mode", lambda session: "core")
    monkeypatch.setattr(jobs, "build_probes", lambda settings: [(n, lambda now: []) for n in names])
    monkeypatch.setattr(
        jobs, "run_checks", lambda session, now, probes, daily=(): seen.update(daily=set(daily)) or {}
    )
    jobs.health_check_job(db)
    assert seen["daily"] == (set(names) | set(INTERNAL_CHECKS)) - {"Telerivet SMS phone"}


def test_built_in_checks_can_be_daily_too(db):
    q = row(db, 1)
    for _ in range(6):
        attempt(db, q, text="boom")
    db.commit()
    run_checks(db, NOON, daily={"Send failures"})
    assert "send_failures" in {a.key for a in alerts(db)}
    db.query(ReminderAttempt).delete()
    db.commit()
    run_checks(db, NOON + timedelta(minutes=30), daily={"Send failures"})
    assert "send_failures" in {a.key for a in alerts(db)}  # not looked at again until tomorrow
    run_checks(db, NOON + timedelta(days=1), daily={"Send failures"})
    assert alerts(db) == []


def test_changed_daily_checks_run_again_the_same_day_after_a_deploy(db, monkeypatch):
    from app.engine import health

    calls, probe = _counting_probe([])
    run_checks(db, NOON, [("OpenAI", probe)], daily={"OpenAI"})
    monkeypatch.setattr(health, "DAILY_CHECKS_VERSION", health.DAILY_CHECKS_VERSION + 1)
    run_checks(db, NOON + timedelta(minutes=30), [("OpenAI", probe)], daily={"OpenAI"})
    run_checks(db, NOON + timedelta(minutes=60), [("OpenAI", probe)], daily={"OpenAI"})
    assert len(calls) == 2
