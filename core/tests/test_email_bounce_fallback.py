"""A reminder email that bounces in the same week falls back to the client's next channel (Prince, 12 Dec 2026):
email -> Viber -> SMS -> WhatsApp, only with a mobile. Logged like any fallback."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.engine.bounces import poll_bounces
from app.engine.schedule import DEFAULT_WINDOWS
from app.models import EngineCycle, ReminderAttempt, ReminderEvent, ReminderQueue

SENT_AT = datetime(2026, 12, 14, 1, 5, tzinfo=UTC)  # Mon 09:05 Manila
BOUNCE_MS = int((SENT_AT + timedelta(minutes=3)).timestamp() * 1000)


class Mail:
    def __init__(self, *items):
        self.items = list(items)

    def configured(self):
        return True

    def bounce_messages(self, since_days):
        return self.items


def bounce(address, ms=BOUNCE_MS, mid="b1"):
    return {"id": mid, "subject": "Delivery Status Notification (Failure)",
            "snippet": f"Address not found. Your message wasn't delivered to {address} because the address couldn't be found.",
            "internal_ms": ms}  # fmt: skip


def sent_email(db, *, email="ap@client.ph", mobile="639171112222", status="SENT", n=1):
    cyc = db.scalar(select(EngineCycle)) or EngineCycle(
        start_at=datetime(2026, 12, 13, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 20, 16, tzinfo=UTC),
        status="open",
    )
    db.add(cyc)
    db.flush()
    r = ReminderQueue(cycle_id=cyc.id, group_key=f"G{n}", kind="TEXT", channel="email", status=status,
                      contact_number=mobile, contact_email=email, invoice_snapshot={"invoices": []}, sent_at=SENT_AT)  # fmt: skip
    db.add(r)
    db.flush()
    db.add(ReminderAttempt(queue_id=r.id, channel="email", provider="gmail", started_at=SENT_AT, finished_at=SENT_AT,
                           outcome="SENT", dry_run=False))  # fmt: skip
    db.commit()
    return r


def events(db, r):
    return [
        (e.event, e.reason_code)
        for e in db.scalars(select(ReminderEvent).where(ReminderEvent.queue_id == r.id))
    ]


def test_a_bounced_reminder_email_moves_to_viber_the_same_week(db):
    r = sent_email(db)
    out = poll_bounces(db, Mail(bounce("AP@client.ph")))
    db.refresh(r)
    assert (r.channel, r.status) == ("viber", "PENDING")
    assert ("FALLBACK", "EMAIL_BOUNCED") in events(db, r)
    assert out["fell_back"] == 1


def test_without_a_mobile_the_bounced_reminder_is_marked_failed(db):
    r = sent_email(db, mobile=None)
    poll_bounces(db, Mail(bounce("ap@client.ph")))
    db.refresh(r)
    assert (r.status, r.reason_code) == ("FAILED", "NO_FALLBACK")


def test_an_old_bounce_or_another_address_changes_nothing(db):
    r = sent_email(db)
    earlier = int((SENT_AT - timedelta(days=2)).timestamp() * 1000)
    poll_bounces(db, Mail(bounce("ap@client.ph", ms=earlier, mid="old"), bounce("other@x.ph", mid="b2")))
    db.refresh(r)
    assert (r.channel, r.status) == ("email", "SENT")


def test_a_bounce_seen_twice_falls_back_once(db):
    r = sent_email(db)
    poll_bounces(db, Mail(bounce("ap@client.ph")))
    poll_bounces(db, Mail(bounce("ap@client.ph")))
    assert [e for e in events(db, r) if e[0] == "FALLBACK"] == [("FALLBACK", "EMAIL_BOUNCED")]


def test_bounces_are_checked_every_30_minutes_through_the_sending_day():
    w = next(w for w in DEFAULT_WINDOWS if w.job == "bounce_watch")
    assert (w.start, w.end, w.every_minutes) == ("06:30", "19:30", 30)


def test_migration_moves_a_default_bounce_schedule_to_every_30_minutes(db, migrated_db):
    import os
    import subprocess
    import sys

    from app.models import EngineSchedule
    from tests.conftest import CORE_DIR

    env = {**os.environ, "DATABASE_URL": migrated_db}
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "0029"], cwd=CORE_DIR, env=env, check=True,
                   capture_output=True)  # fmt: skip
    db.merge(EngineSchedule(job="bounce_watch", days=[0, 1, 2, 3, 4, 5, 6], start_time="06:30", end_time="06:40",
                            every_minutes=600, tz="Asia/Manila", enabled=True))  # fmt: skip
    db.commit()
    db.close()
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=CORE_DIR, env=env, check=True,
                   capture_output=True)  # fmt: skip
    row = db.get(EngineSchedule, "bounce_watch")
    assert (row.start_time, row.end_time, row.every_minutes, row.enabled) == ("06:30", "19:30", 30, True)
