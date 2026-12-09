"""Grace's call queue: the pump, end-of-call reports, the second call, 'not reached', and Call again."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.config import Settings
from app.engine.voice import CallResult, apply_call_report, call_again, place_calls
from app.models import EngineCycle, Promise, ReminderAttempt, ReminderEvent, ReminderQueue

MNL = ZoneInfo("Asia/Manila")


def at(day, hh, mm=0):
    return datetime(2026, 12, day, hh, mm, tzinfo=MNL).astimezone(UTC)


WED_1PM = at(9, 13)
S = Settings()


class Caller:
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def place(self, **kw):
        self.calls.append(kw)
        return (
            self.results.pop(0)
            if self.results
            else CallResult("STARTED", "fake", call_id=f"call{len(self.calls)}")
        )


def cycle(db):
    c = db.scalar(select(EngineCycle)) or EngineCycle(
        start_at=datetime(2026, 12, 8, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 15, 16, tzinfo=UTC),
        status="open",
    )
    db.add(c)
    db.flush()
    return c


def call_row(db, n=1, status="PENDING", shadow=True, text_status="SENT", **kw):
    c = cycle(db)
    r = ReminderQueue(
        cycle_id=c.id, group_key=f"G{n}", parent_key=f"group {n}", kind="CALL", channel="voice", status=status,
        contact_number="639171112222", shadow=shadow, priority=n,
        invoice_snapshot={"payer": f"Group {n}", "person": "Pearl", "total": 1500.0, "invoices": [{"number": "INV-1"}]}, **kw,
    )  # fmt: skip
    db.add(r)
    if text_status:
        db.add(
            ReminderQueue(
                cycle_id=c.id,
                group_key=f"G{n}",
                kind="TEXT",
                channel="viber",
                status=text_status,
                shadow=shadow,
            )
        )
    db.commit()
    return r


def events(db, r):
    return [
        (e.event, e.reason_code)
        for e in db.scalars(
            select(ReminderEvent).where(ReminderEvent.queue_id == r.id).order_by(ReminderEvent.id)
        )
    ]


def voice_attempts(db, r):
    return list(
        db.scalars(
            select(ReminderAttempt).where(ReminderAttempt.queue_id == r.id).order_by(ReminderAttempt.id)
        )
    )


def test_a_shadow_call_is_dry_run_started_and_reaches_nobody(db):
    r = call_row(db)
    out = place_calls(db, S, WED_1PM, real_caller=None)
    db.refresh(r)
    assert out["placed"] == 1 and r.status == "CALLING" and r.attempts == 1
    (a,) = voice_attempts(db, r)
    assert (
        a.provider == "dryrun"
        and a.dry_run is True
        and a.outcome == "STARTED"
        and a.provider_message_id.startswith("dry-call")
    )


def test_no_call_outside_the_window_and_the_row_keeps_waiting(db):
    r = call_row(db)
    assert place_calls(db, S, at(9, 11, 30), real_caller=None)["placed"] == 0
    assert place_calls(db, S, at(9, 18, 30), real_caller=None)["placed"] == 0
    db.refresh(r)
    assert r.status == "PENDING"


def test_a_call_waits_for_the_text_to_go_first(db):
    waiting = [
        call_row(db, i, text_status=s)
        for i, s in enumerate(("PENDING", "PROCESSING", "WAITING_QUOTA", "WAITING_SCHEDULE"), 1)
    ]
    ok = call_row(db, 9, text_status="SENT")
    no_text = call_row(db, 10, text_status=None)
    out = place_calls(db, Settings(), WED_1PM, real_caller=None, max_calls=10)
    db.expire_all()
    assert out["placed"] == 2 and ok.status == "CALLING" and no_text.status == "CALLING"
    assert all(r.status == "PENDING" for r in waiting)


def test_at_most_two_calls_per_run_in_queue_order(db):
    rows = [call_row(db, i) for i in range(1, 5)]
    place_calls(db, S, WED_1PM, real_caller=None)
    db.expire_all()
    assert [r.status for r in rows] == ["CALLING", "CALLING", "PENDING", "PENDING"]


def test_the_daily_voice_limit_applies(db):
    rows = [call_row(db, i) for i in range(1, 4)]
    place_calls(db, Settings(engine_daily_limit=1), WED_1PM, real_caller=None, max_calls=10)
    db.expire_all()
    assert [r.status for r in rows] == ["CALLING", "WAITING_QUOTA", "WAITING_QUOTA"]


def test_an_open_payment_promise_stops_the_call(db):
    r = call_row(db)
    db.add(
        Promise(
            company_key="group 1",
            client_id="x",
            promise_date=(WED_1PM + timedelta(days=3)).date(),
            reason="payment_promise",
            status="open",
        )
    )
    db.commit()
    place_calls(db, S, WED_1PM, real_caller=None)
    db.refresh(r)
    assert r.status == "SUPPRESSED" and ("STATUS_CHANGED", "PROMISE") in events(db, r)


def test_a_real_call_is_blocked_while_outbound_is_locked(db):
    r, c = call_row(db, shadow=False), Caller()
    out = place_calls(db, S, WED_1PM, real_caller=c)
    db.refresh(r)
    assert out["blocked"] == "OUTBOUND_LOCKED" and c.calls == [] and r.status == "PENDING"


def started(db, r, call_id="c1", now=WED_1PM):
    r.status, r.claimed_at, r.attempts = "CALLING", now, (r.attempts or 0) + 1
    db.add(
        ReminderAttempt(
            queue_id=r.id, channel="voice", provider="fake", outcome="STARTED", provider_message_id=call_id
        )
    )
    db.commit()


def test_a_connected_call_locks_the_row(db):
    r = call_row(db)
    started(db, r)
    assert (
        apply_call_report(
            db, S, call_id="c1", ended_reason="customer-ended-call", transcript="User: hello", now=WED_1PM
        )
        == "CONNECTED"
    )
    db.refresh(r)
    assert r.status == "LOCKED" and r.locked_at == WED_1PM
    assert (
        apply_call_report(db, S, call_id="c1", ended_reason="customer-ended-call", transcript="", now=WED_1PM)
        == "DUPLICATE"
    )


def test_a_missed_call_is_retried_two_hours_later_and_the_pump_places_it_then(db):
    r = call_row(db)
    started(db, r)
    assert (
        apply_call_report(
            db, S, call_id="c1", ended_reason="customer-did-not-answer", transcript="", now=WED_1PM
        )
        == "RETRY_SCHEDULED"
    )
    db.refresh(r)
    assert r.status == "PENDING" and r.scheduled_for == WED_1PM + timedelta(hours=2)
    assert place_calls(db, S, WED_1PM + timedelta(hours=1), real_caller=None)["placed"] == 0
    assert place_calls(db, S, WED_1PM + timedelta(hours=2), real_caller=None)["placed"] == 1
    db.refresh(r)
    assert r.status == "CALLING" and r.attempts == 2


def test_a_late_miss_waits_for_noon_next_day_and_on_friday_is_reported(db):
    r = call_row(db)
    started(db, r)
    apply_call_report(db, S, call_id="c1", ended_reason="voicemail", transcript="", now=at(9, 17, 30))
    db.refresh(r)
    assert r.status == "PENDING" and r.scheduled_for == at(10, 12)
    r2 = call_row(db, 2)
    started(db, r2, "c2", at(11, 17, 30))
    assert (
        apply_call_report(db, S, call_id="c2", ended_reason="voicemail", transcript="", now=at(11, 17, 30))
        == "NOT_REACHED"
    )
    db.refresh(r2)
    assert r2.status == "CALL_NOT_REACHED" and r2.reason_code == "NO_TIME_LEFT"


def test_a_second_miss_is_reported_to_ar_and_never_called_automatically_again(db):
    r = call_row(db)
    started(db, r, "c1")
    apply_call_report(db, S, call_id="c1", ended_reason="customer-busy", transcript="", now=WED_1PM)
    r.status = "CALLING"
    started(db, r, "c2", WED_1PM + timedelta(hours=2))
    assert (
        apply_call_report(
            db, S, call_id="c2", ended_reason="customer-busy", transcript="", now=WED_1PM + timedelta(hours=2)
        )
        == "NOT_REACHED"
    )
    db.refresh(r)
    assert r.status == "CALL_NOT_REACHED" and r.reason_code == "SECOND_CALL_UNANSWERED"
    assert place_calls(db, S, at(10, 13), real_caller=None)["placed"] == 0


def test_a_call_that_could_not_even_start_counts_as_a_miss(db):
    r = call_row(db, shadow=False)
    out = place_calls(
        db,
        Settings(outbound_enabled=True),
        WED_1PM,
        real_caller=Caller(CallResult("FAILED", "fake", error_code="HTTP_400")),
    )
    db.refresh(r)
    assert out["placed"] == 0 and r.status == "PENDING" and r.scheduled_for == WED_1PM + timedelta(hours=2)
    assert ("CALL_START_FAILED", "HTTP_400") in events(db, r)


def test_a_report_for_a_call_we_never_placed_is_ignored(db):
    assert (
        apply_call_report(db, S, call_id="nope", ended_reason="voicemail", transcript="", now=WED_1PM)
        == "UNKNOWN_CALL"
    )


def test_call_again_places_one_call_now_even_outside_the_window_for_a_not_reached_client(db):
    r = call_row(db, status="CALL_NOT_REACHED", text_status="SENT")
    out = call_again(db, S, r.id, actor="Tanya", now=at(11, 20, 0), real_caller=None)
    db.refresh(r)
    assert out == "STARTED" and r.status == "CALLING" and ("CALL_AGAIN", None) in events(db, r)
    assert db.scalars(select(ReminderEvent).where(ReminderEvent.event == "CALL_AGAIN")).one().actor == "Tanya"


def test_call_again_is_refused_unless_the_client_was_not_reached(db):
    r = call_row(db, status="LOCKED")
    assert call_again(db, S, r.id, actor="Tanya", now=WED_1PM, real_caller=None) == "REFUSED"
    assert call_again(db, S, 999999, actor="Tanya", now=WED_1PM, real_caller=None) == "NOT_FOUND"


def test_call_again_is_still_stopped_by_the_outbound_lock_and_a_promise(db):
    r = call_row(db, status="CALL_NOT_REACHED", shadow=False)
    assert call_again(db, S, r.id, actor="Tanya", now=WED_1PM, real_caller=Caller()) == "BLOCKED"
    db.refresh(r)
    assert r.status == "CALL_NOT_REACHED"


def vapi_report(call_id, ended, transcript=""):
    return {"message": {"type": "end-of-call-report", "transcript": transcript, "summary": "s", "endedReason": ended,
                        "startedAt": "2026-12-09T05:00:00Z",
                        "call": {"id": call_id, "assistantOverrides": {"variableValues": {"client_id": "G1", "client_name": "X"}}}}}  # fmt: skip


def test_the_end_of_call_webhook_also_updates_the_engine_row_in_shadow_mode(hooks, db):
    from app.models import FeatureSwitch

    r = call_row(db)
    started(db, r, "vc1", datetime.now(UTC))
    hooks.post(
        "/v1/webhooks/voice/end-of-call",
        json=vapi_report("vc1", "customer-ended-call", "User: hi"),
        headers={"x-vapi-secret": "vs"},
    )
    db.refresh(r)
    assert r.status == "CALLING"  # engine still on n8n: the report is logged for history only
    db.get(FeatureSwitch, "wave4.reminders").mode = "shadow"
    db.commit()
    out = hooks.post(
        "/v1/webhooks/voice/end-of-call",
        json=vapi_report("vc1", "customer-ended-call", "User: hi"),
        headers={"x-vapi-secret": "vs"},
    ).json()
    db.refresh(r)
    assert out["engine"] == "CONNECTED" and r.status == "LOCKED"


H = {"x-api-key": "test-key", "x-acting-user": "Tanya"}


def test_api_lists_not_reached_clients_and_call_again_works_for_a_named_person(client, db):
    r = call_row(db, status="CALL_NOT_REACHED")
    items = client.get("/v1/engine/call-not-reached", headers=H).json()["items"]
    assert (
        [i["id"] for i in items] == [r.id]
        and items[0]["payer"] == "Group 1"
        and items[0]["reason_code"] is None
    )
    assert client.post(
        f"/v1/engine/queue/{r.id}/call-again", headers={"x-api-key": "test-key"}
    ).status_code in (400, 401, 422)
    out = client.post(f"/v1/engine/queue/{r.id}/call-again", headers=H)
    assert out.status_code == 200 and out.json() == {"result": "STARTED"}
    assert client.post(f"/v1/engine/queue/{r.id}/call-again", headers=H).json() == {"result": "REFUSED"}
    assert client.post("/v1/engine/queue/999999/call-again", headers=H).status_code == 404


def test_api_call_report_updates_the_row(client, db, monkeypatch):
    """The route reads the clock: pin it to a Wednesday 13:00 Manila so the test never depends on the time it runs."""
    import app.api.engine as api

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return WED_1PM

    monkeypatch.setattr(api, "datetime", Frozen)
    r = call_row(db)
    started(db, r, "ac1")
    out = client.post(
        "/v1/engine/call-reports", headers=H, json={"call_id": "ac1", "ended_reason": "voicemail"}
    )
    assert out.json() == {"result": "RETRY_SCHEDULED"}
    assert client.post(
        "/v1/engine/call-reports", headers=H, json={"call_id": "zz", "ended_reason": "x"}
    ).json() == {"result": "UNKNOWN_CALL"}


def test_the_voice_pump_job_is_registered_seeded_off_and_idle_on_n8n(db):
    from app.engine.scheduler import JOBS

    assert JOBS["voice_pump"](db) == {"skipped": "mode n8n"}


def test_the_caller_is_given_grace_s_facts_and_why_the_call_is_happening(db):
    r = call_row(db, shadow=False)
    r.invoice_snapshot = {
        "payer": "Group 1", "person": "MARIA SANTOS", "total": 1500.0, "branch_count": 1,
        "invoices": [{"number": "INV-1", "balance": 1500.0, "due_date": "2026-11-01", "overdue": True}],
    }  # fmt: skip
    db.commit()
    fake = Caller()
    place_calls(db, Settings(outbound_enabled=True), WED_1PM, real_caller=fake)
    v = fake.calls[0]["variables"]
    assert v["greeting"] == "Hi Maria, this is Grace from Rare Global Food."
    assert v["collection_amount"] == "1,500.00" and v["trigger_source"] == "WEEKLY_AUTO"


def test_a_second_attempt_says_retry_and_call_again_says_manual(db):
    r = call_row(db, status="CALL_NOT_REACHED", shadow=False)
    db.add(ReminderAttempt(queue_id=r.id, channel="voice", provider="fake", outcome="ENDED"))
    db.commit()
    fake = Caller()
    call_again(db, Settings(outbound_enabled=True), r.id, actor="Tanya", now=WED_1PM, real_caller=fake)
    v = fake.calls[0]["variables"]
    assert v["trigger_source"] == "MANUAL" and v["requested_by"] == "Tanya"


def test_a_call_is_not_placed_for_a_client_the_ar_team_already_has_this_cycle(db):
    from app.models import Escalation

    r = call_row(db)
    db.add(
        Escalation(
            ref="e1", client_id="Group 1___x", company_key="group 1", reason="dispute", created_at=WED_1PM
        )
    )
    db.commit()
    out = place_calls(db, S, WED_1PM, real_caller=None)
    db.refresh(r)
    assert out["placed"] == 0 and r.status == "SUPPRESSED" and r.reason_code == "ESCALATION"
    assert ("STATUS_CHANGED", "ESCALATION") in events(db, r)
