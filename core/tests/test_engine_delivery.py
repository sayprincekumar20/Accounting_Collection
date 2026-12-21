"""Sending a queued text (dry-run or through a provider): retry, fallback, unknown outcomes, receipts, no double send."""

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.config import Settings
from app.engine.composer import compose
from app.engine.delivery import (
    DryRunTransport,
    ProviderSender,
    SendResult,
    apply_receipt,
    deliver_text,
    reclaim_stuck,
    release_batch,
)
from app.models import EngineCycle, ReminderAttempt, ReminderEvent, ReminderQueue

NOW = datetime(2026, 12, 9, 5, 0, tzinfo=UTC)
SNAP = {
    "payer": "Famous Group", "person": "Pearl Santos",
    "invoices": [{"number": "INV-1", "balance": 1000.0, "due_date": "2026-11-01", "overdue": True, "customer_name": "Branch 0"}],
}  # fmt: skip


class Fake:
    """Returns scripted results; remembers every call."""

    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def send(self, *, channel, to, text, statement, ref):
        self.calls.append({"channel": channel, "to": to, "text": text, "statement": statement})
        return (
            self.results.pop(0)
            if self.results
            else SendResult("SENT", "fake", provider_message_id=f"id{len(self.calls)}")
        )


def row(
    db, n=1, channel="viber", status="PROCESSING", mobile="639171112222", email="a@f.ph", shadow=False, **kw
):
    cyc = db.scalar(select(EngineCycle)) or EngineCycle(
        start_at=datetime(2026, 12, 8, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 15, 16, tzinfo=UTC),
        status="open",
    )
    db.add(cyc)
    db.flush()
    r = ReminderQueue(
        cycle_id=cyc.id, group_key=f"G{n}", kind="TEXT", channel=channel, status=status, contact_number=mobile,
        contact_email=email, invoice_snapshot=SNAP, shadow=shadow, claimed_at=NOW, **kw,
    )  # fmt: skip
    db.add(r)
    db.commit()
    return r


def events(db, r):
    return [
        (e.event, e.reason_code)
        for e in db.scalars(
            select(ReminderEvent).where(ReminderEvent.queue_id == r.id).order_by(ReminderEvent.id)
        )
    ]


def attempts(db, r):
    return list(
        db.scalars(
            select(ReminderAttempt).where(ReminderAttempt.queue_id == r.id).order_by(ReminderAttempt.id)
        )
    )


S = Settings()


def test_a_sent_text_is_recorded_with_its_exact_words_and_the_row_is_sent(db):
    r, f = row(db), Fake(SendResult("SENT", "fake", provider_message_id="m1"))
    assert deliver_text(db, r, S, NOW, f) == "SENT"
    db.refresh(r)
    assert r.status == "SENT" and r.sent_at == NOW and r.attempts == 1
    (a,) = attempts(db, r)
    assert (
        a.outcome == "SENT"
        and a.provider_message_id == "m1"
        and a.message_text == compose("viber", SNAP)
        and not a.dry_run
    )
    assert f.calls[0]["to"] == "639171112222" and ("SENT", None) in events(db, r)


def test_a_shadow_row_goes_through_the_dry_run_transport_and_reaches_nobody(db):
    r = row(db, shadow=True)
    assert deliver_text(db, r, S, NOW, DryRunTransport()) == "SENT"
    db.refresh(r)
    (a,) = attempts(db, r)
    assert r.status == "SENT" and a.dry_run is True and a.outcome == "DRY_RUN" and a.provider == "dryrun"


def test_a_temporary_failure_is_retried_after_1_then_5_then_15_minutes(db):
    r = row(db)
    waits = []
    for _ in range(3):
        r.status = "PROCESSING"
        db.commit()
        assert (
            deliver_text(db, r, S, NOW, Fake(SendResult("RETRY", "fake", error_code="HTTP_503"))) == "RETRY"
        )
        db.refresh(r)
        waits.append(r.scheduled_for - NOW)
        assert r.status == "PENDING"
    assert waits == [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)]
    assert ("RETRY_SCHEDULED", "HTTP_503") in events(db, r)


def test_after_three_retries_the_channel_is_given_up_and_the_fallback_starts(db):
    r = row(db)
    for _ in range(4):
        r.status = "PROCESSING"
        db.commit()
        out = deliver_text(db, r, S, NOW, Fake(SendResult("RETRY", "fake", error_code="HTTP_503")))
    db.refresh(r)
    assert out == "FALLBACK" and r.channel == "whatsapp" and r.status == "PENDING" and r.scheduled_for is None
    assert ("FALLBACK", "RETRIES_EXHAUSTED") in events(db, r)


def test_a_permanent_failure_falls_back_and_the_new_channel_gets_its_own_text(db):
    r = row(db, channel="email", mobile="639171112222")
    assert deliver_text(db, r, S, NOW, Fake(SendResult("FAILED", "fake", error_code="BOUNCE"))) == "FALLBACK"
    db.refresh(r)
    assert (r.channel, r.status) == ("viber", "PENDING") and ("FALLBACK", "BOUNCE") in events(db, r)
    r.status = "PROCESSING"
    db.commit()
    f = Fake()
    deliver_text(db, r, S, NOW, f)
    assert f.calls[0]["text"] == compose("viber", SNAP)


def test_sms_falls_back_to_viber_then_whatsapp_and_then_stops_for_ar(db):
    r = row(db, channel="sms")
    chain = []
    for _ in range(3):
        r.status = "PROCESSING"
        db.commit()
        out = deliver_text(db, r, S, NOW, Fake(SendResult("FAILED", "fake", error_code="INVALID_NUMBER")))
        db.refresh(r)
        chain.append((out, r.channel, r.status))
    assert chain == [
        ("FALLBACK", "viber", "PENDING"),
        ("FALLBACK", "whatsapp", "PENDING"),
        ("FAILED", "whatsapp", "FAILED"),
    ]
    assert r.reason_code == "NO_FALLBACK"


def test_an_email_only_contact_has_nowhere_to_fall_back_to(db):
    r = row(db, channel="email", mobile=None)
    assert deliver_text(db, r, S, NOW, Fake(SendResult("FAILED", "fake", error_code="BOUNCE"))) == "FAILED"
    db.refresh(r)
    assert r.status == "FAILED" and r.reason_code == "NO_FALLBACK"


def test_an_unknown_outcome_is_never_sent_again_automatically(db):
    r = row(db)
    assert (
        deliver_text(db, r, S, NOW, Fake(SendResult("UNKNOWN", "fake", error_code="TIMEOUT_AFTER_SEND")))
        == "UNKNOWN"
    )
    db.refresh(r)
    assert r.status == "UNKNOWN"
    f = Fake()
    r.status = "PROCESSING"  # even if something resets it, an attempt that may have gone out blocks a resend
    db.commit()
    assert deliver_text(db, r, S, NOW, f) == "REFUSED" and f.calls == []


def test_a_row_that_already_has_a_sent_attempt_is_never_sent_twice(db):
    r = row(db)
    deliver_text(db, r, S, NOW, Fake())
    r.status = "PROCESSING"
    db.commit()
    f = Fake()
    assert deliver_text(db, r, S, NOW, f) == "REFUSED" and f.calls == []


def test_only_a_claimed_row_can_be_sent(db):
    r, f = row(db, status="PENDING"), Fake()
    assert deliver_text(db, r, S, NOW, f) == "REFUSED" and f.calls == []


def test_a_real_send_is_blocked_while_outbound_is_locked_and_uses_no_slot(db):
    from app.engine.limits import used_today

    r = row(db, status="PENDING")
    f = Fake()
    out = release_batch(db, S, NOW, real_sender=f)
    assert out["blocked"] == "OUTBOUND_LOCKED" and f.calls == []
    db.refresh(r)
    assert r.status == "PENDING" and ("BLOCKED", "OUTBOUND_LOCKED") in events(db, r)
    assert used_today(db, NOW.date(), shadow=False) == {}


def test_a_release_sends_up_to_the_limit_and_the_rest_wait_for_tomorrow(db):
    rows = [row(db, n, status="PENDING", shadow=True, priority=n) for n in range(3)]
    out = release_batch(db, Settings(engine_daily_limit=2), NOW, real_sender=None)
    assert out["sent"] == 2 and out["waiting_quota"] == 1
    db.expire_all()
    assert [r.status for r in rows] == ["SENT", "SENT", "WAITING_QUOTA"]


def test_a_release_skips_rows_scheduled_for_later_and_rows_that_are_calls(db):
    later = row(db, 1, status="PENDING", shadow=True, scheduled_for=NOW + timedelta(minutes=5))
    call = row(db, 2, status="PENDING", shadow=True, channel="voice")
    call.kind = "CALL"
    db.commit()
    assert release_batch(db, S, NOW, real_sender=None)["sent"] == 0
    db.expire_all()
    assert later.status == "PENDING" and call.status == "PENDING"


def sent(db, r, mid="m1"):
    deliver_text(db, r, S, NOW, Fake(SendResult("SENT", "fake", provider_message_id=mid)))
    db.refresh(r)


def test_a_delivered_receipt_marks_the_row_delivered_and_locked(db):
    r = row(db)
    sent(db, r)
    assert apply_receipt(db, S, "m1", "delivered", NOW) == "DELIVERED"
    db.refresh(r)
    assert r.status == "DELIVERED" and r.locked_at == NOW
    assert apply_receipt(db, S, "m1", "delivered", NOW) == "DUPLICATE"


def test_a_late_failed_receipt_never_undoes_a_delivered_one(db):
    r = row(db)
    sent(db, r)
    apply_receipt(db, S, "m1", "delivered", NOW)
    assert apply_receipt(db, S, "m1", "failed", NOW, reason="LATE") == "IGNORED"
    db.refresh(r)
    assert r.status == "DELIVERED"


def test_a_failed_receipt_before_delivery_starts_the_fallback(db):
    r = row(db)
    sent(db, r)
    assert apply_receipt(db, S, "m1", "failed", NOW, reason="UNDELIVERABLE") == "FALLBACK"
    db.refresh(r)
    assert (
        r.channel == "whatsapp"
        and r.status == "PENDING"
        and ("RECEIPT_FAILED", "UNDELIVERABLE") in events(db, r)
    )
    assert attempts(db, r)[0].outcome == "FAILED"


def test_a_receipt_for_a_message_we_never_sent_is_ignored_not_guessed(db):
    assert apply_receipt(db, S, "nope", "delivered", NOW) == "UNKNOWN_MESSAGE"


def test_a_row_stuck_while_processing_is_reclaimed_only_if_nothing_was_sent(db):
    clean = row(db, 1)
    clean.claimed_at = NOW - timedelta(minutes=11)
    sentish = row(db, 2)
    sentish.claimed_at = NOW - timedelta(minutes=11)
    db.add(
        ReminderAttempt(
            queue_id=sentish.id, channel="viber", provider="fake", outcome="UNKNOWN", provider_message_id="p9"
        )
    )
    fresh = row(db, 3)
    fresh.claimed_at = NOW - timedelta(minutes=2)
    db.commit()
    assert reclaim_stuck(db, NOW) == {"reclaimed": 1, "unknown": 1}
    db.expire_all()
    assert (clean.status, sentish.status, fresh.status) == ("PENDING", "UNKNOWN", "PROCESSING")


def provider(status=None, exc=None):
    def handler(req):
        if exc:
            raise exc
        return httpx.Response(status, json={"id": "tm1"})

    s = Settings(
        telerivet_api_key="k", telerivet_project_id="P", telerivet_sms_phone_id="R", outbound_enabled=True
    )
    return ProviderSender(s, http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_provider_answers_are_sorted_into_sent_retry_failed_and_unknown():
    kw = {"channel": "sms", "to": "639171112222", "text": "hi", "statement": None, "ref": "r"}
    assert (
        provider(200).send(**kw).outcome == "SENT" and provider(200).send(**kw).provider_message_id == "tm1"
    )
    assert provider(503).send(**kw).outcome == "RETRY" and provider(429).send(**kw).outcome == "RETRY"
    assert provider(400).send(**kw).outcome == "FAILED" and provider(404).send(**kw).outcome == "FAILED"
    assert provider(exc=httpx.ConnectTimeout("x")).send(**kw).outcome == "RETRY"  # never reached the provider
    assert provider(exc=httpx.ReadTimeout("x")).send(**kw).outcome == "UNKNOWN"  # it may have accepted it


def test_a_channel_that_needs_a_pdf_file_is_blocked_until_its_provider_can_send_files():
    r = provider(200).send(channel="viber", to="639171112222", text="hi", statement=None, ref="r")
    assert (
        r.outcome == "BLOCKED" and r.error_code == "NO_STATEMENT"
    )  # a file channel never goes out without its PDF
    r = provider(200).send(channel="whatsapp", to="639171112222", text="hi", statement=None, ref="r")
    assert (
        r.outcome == "BLOCKED" and r.error_code == "NO_FILE_SUPPORT"
    )  # no public address to link the file from


def test_an_email_row_walks_the_email_chain_viber_then_sms_then_whatsapp(db):
    r = row(db, channel="email")
    seen = []
    for _ in range(4):
        r.status = "PROCESSING"
        db.commit()
        deliver_text(db, r, S, NOW, Fake(SendResult("FAILED", "fake", error_code="X")))
        db.refresh(r)
        seen.append((r.channel, r.status))
    assert seen == [("viber", "PENDING"), ("sms", "PENDING"), ("whatsapp", "PENDING"), ("whatsapp", "FAILED")]


def test_the_text_jobs_are_registered_but_do_nothing_while_the_engine_is_on_n8n(db):
    from app.engine.scheduler import JOBS, tick
    from app.models import EngineSchedule

    r = row(db, status="PENDING", shadow=True)
    ran = tick(db, datetime(2026, 12, 9, 2, 0, tzinfo=UTC))
    assert ran == ["heartbeat", "sales_decisions"]  # the text jobs are seeded disabled: not run
    assert db.get(EngineSchedule, "text_release").enabled is False
    assert JOBS["text_release"](db) == {"skipped": "mode n8n"} and JOBS["quota_release"](db) == {
        "skipped": "mode n8n"
    }
    db.refresh(r)
    assert r.status == "PENDING"


def test_in_shadow_mode_the_text_job_dry_runs_the_pending_rows(db):
    from app.engine.scheduler import JOBS
    from app.models import FeatureSwitch

    r = row(db, status="PENDING", shadow=True)
    db.get(FeatureSwitch, "wave4.reminders").mode = "shadow"
    db.commit()
    out = JOBS["text_release"](db)
    db.refresh(r)
    assert out["sent"] == 1 and r.status == "SENT" and attempts(db, r)[0].dry_run is True
