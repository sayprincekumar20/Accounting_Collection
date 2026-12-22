"""An approval shows in the queue at once (Prince, 22 Dec 2026), and rebuilding at any moment can never cause a second
send: a row being sent is locked, re-read, and left alone by the builder."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_engine
from app.engine.limits import claim_for_send
from app.engine.queue_builder import build_cycle
from app.engine.queue_refresh import refresh_after_approval
from app.models import Approval, FeatureSwitch, ReminderQueue
from tests.test_queue_builder import NOW, seed

S = Settings()
OLD_ID = "FAMOUS GROUP___ar@famous.ph"


def approve(db, at=NOW, **kw):
    db.merge(Approval(company_key="famous group", client_id=OLD_ID, client_name="Famous Group", approved=True,
                      approved_by="Ana", approved_at=at, **kw))  # fmt: skip
    db.commit()


@pytest.fixture()
def live(db):
    seed(db, approve=False)
    db.get(FeatureSwitch, "wave4.reminders").mode = "core"
    db.commit()
    build_cycle(db, S, NOW, shadow=False, dry_run=False)
    return db


def rows(db):
    db.expire_all()
    return {r.kind: r for r in db.scalars(select(ReminderQueue))}


def test_an_approval_is_in_the_queue_at_once_with_its_day(live):
    assert {r.status for r in rows(live).values()} == {"WAITING_APPROVAL"}
    approve(live)
    out = refresh_after_approval(live, S, [OLD_ID], NOW)
    assert out["built"] is True
    assert {r.status for r in rows(live).values()} == {"PENDING"}
    [c] = out["clients"]
    assert c["client_id"] == OLD_ID and c["status"] == "PENDING" and c["planned_day"] == "2026-12-09"
    assert sorted(c["kinds"]) == ["CALL", "TEXT"]


def test_removing_an_approval_takes_the_client_out_at_once(live):
    approve(live)
    refresh_after_approval(live, S, [OLD_ID], NOW)
    live.get(Approval, "famous group").approved = False
    live.commit()
    [c] = refresh_after_approval(live, S, [OLD_ID], NOW)["clients"]
    assert c["status"] == "WAITING_APPROVAL"


def test_an_evening_approval_does_not_wait_for_the_next_morning(live):
    evening = NOW + timedelta(hours=8)  # Wednesday 21:00 Manila, after the 5-minute job stopped
    approve(live, at=evening)
    [c] = refresh_after_approval(live, S, [OLD_ID], evening)["clients"]
    assert c["status"] == "WAITING_SCHEDULE" and c["planned_day"] == "2026-12-10"


def test_a_weekend_approval_is_for_next_week_and_changes_nothing_now(live):
    saturday = datetime(2026, 12, 12, 4, 0, tzinfo=UTC)
    approve(live, at=saturday)
    out = refresh_after_approval(live, S, [OLD_ID], saturday)
    assert out == {"built": False, "why": "WEEKEND", "clients": []}
    assert {r.status for r in rows(live).values()} == {"WAITING_APPROVAL"}


def test_a_client_the_engine_cannot_list_is_said_so(live):
    [c] = refresh_after_approval(live, S, ["NOBODY___x"], NOW)["clients"]
    assert c["status"] == "NOT_LISTED"


def test_nothing_is_built_while_the_engine_is_off(live):
    live.get(FeatureSwitch, "wave4.reminders").mode = "n8n"
    live.commit()
    assert refresh_after_approval(live, S, [OLD_ID], NOW)["why"] == "ENGINE_OFF"


def other(sql):
    with get_engine().begin() as c:
        c.execute(text(sql))


def test_the_builder_leaves_a_row_that_started_sending_meanwhile(live):
    approve(live)
    refresh_after_approval(live, S, [OLD_ID], NOW)
    seen = live.scalars(select(ReminderQueue)).all()  # this session still remembers PENDING
    assert {r.status for r in seen} == {"PENDING"}
    other("update reminder_queue set status='PROCESSING', claimed_at=now()")
    live.get(Approval, "famous group").approved = False
    build_cycle(live, S, NOW, shadow=False, dry_run=False)
    assert {r.status for r in rows(live).values()} == {"PROCESSING"}


def test_a_row_changed_meanwhile_is_not_sent(live):
    approve(live)
    refresh_after_approval(live, S, [OLD_ID], NOW)
    row = live.scalar(select(ReminderQueue).where(ReminderQueue.kind == "TEXT"))
    assert row.status == "PENDING"
    other("update reminder_queue set status='WAITING_APPROVAL'")  # AR removed the approval a moment ago
    assert claim_for_send(live, row, S, NOW.date()) is False
    assert rows(live)["TEXT"].status == "WAITING_APPROVAL"


def test_a_client_is_found_by_its_company_whatever_its_email_says(live):
    approve(live)
    [c] = refresh_after_approval(live, S, ["Famous Group___another@famous.ph"], NOW)["clients"]
    assert c["status"] == "PENDING"


def test_builds_started_together_make_each_row_once(db):
    seed(db, approve=False)
    approve(db)
    go = Barrier(4)

    def one(_):
        with Session(get_engine()) as s:
            go.wait()
            return build_cycle(s, S, NOW, shadow=False, dry_run=False)["rows_created"]

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(one, range(4))) == [0, 0, 0, 2]
    assert set(rows(db)) == {"TEXT", "CALL"}


def test_the_api_answers_for_the_approved_clients(live, client):
    r = client.post("/v1/engine/queue/refresh", json={"client_ids": [OLD_ID]})
    assert r.status_code == 200 and set(r.json()) == {"built", "why", "clients"}
