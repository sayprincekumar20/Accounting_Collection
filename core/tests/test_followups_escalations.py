"""Call follow-ups are not escalations; escalations have four statuses, one open case per client across channels, and a
separate 'resolved by'."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import (
    ClientMessage,
    EngineCycle,
    Escalation,
    FeatureSwitch,
    Promise,
    ReminderAttempt,
    ReminderQueue,
)
from app.services import context as svc
from app.services.issues import update_status

CID = "ZOHO FORM TEST ACCOUNT___1"
H = {"X-API-Key": "test-key", "X-Acting-User": "Joanna"}


def test_the_same_issue_on_another_channel_joins_the_open_case(db):
    a = svc.escalate(db, actor="ai", client_id=CID, client_name="Z", channel="email", reason="Disputes 29092",
                     summary="Amount is wrong")  # fmt: skip
    b = svc.escalate(db, actor="ai", client_id="ZOHO FORM TEST ACCOUNT___0917", client_name="Z", channel="viber",
                     reason="Disputes 29092 again", summary="Still wrong")  # fmt: skip
    assert a == b
    row = db.scalar(select(Escalation).where(Escalation.ref == a))
    assert "Amount is wrong" in row.summary and "[VIBER] Still wrong" in row.summary
    assert db.query(Escalation).count() == 1


def test_a_resolved_case_is_not_reopened_by_a_new_issue(db):
    a = svc.escalate(db, actor="ai", client_id=CID, client_name="Z", channel="email", reason="r", summary="s")
    db.scalar(select(Escalation).where(Escalation.ref == a)).status = "resolved"
    db.commit()
    b = svc.escalate(
        db, actor="ai", client_id=CID, client_name="Z", channel="sms", reason="new", summary="new"
    )
    assert a != b


def test_a_client_writing_back_reopens_a_case_waiting_for_them(db):
    a = svc.escalate(db, actor="ai", client_id=CID, client_name="Z", channel="email", reason="r", summary="s")
    db.scalar(select(Escalation).where(Escalation.ref == a)).status = "waiting_customer"
    db.commit()
    assert (
        svc.escalate(
            db, actor="ai", client_id=CID, client_name="Z", channel="email", reason="r", summary="reply"
        )
        == a
    )
    assert db.scalar(select(Escalation.status).where(Escalation.ref == a)) == "open"


def test_four_statuses_and_who_resolved_it(db):
    ref = svc.escalate(
        db, actor="ai", client_id=CID, client_name="Z", channel="email", reason="r", summary="s"
    )
    update_status(db, None, entry_id=ref, status="IN_PROGRESS", note="", actor="Joanna")
    update_status(
        db,
        None,
        entry_id=ref,
        status="WAITING_FOR_CUSTOMER",
        note="asked for the deposit slip",
        actor="Joanna",
    )
    row = db.scalar(select(Escalation).where(Escalation.ref == ref))
    assert row.status == "waiting_customer" and row.assigned_to == "Joanna" and row.resolved_by == ""
    update_status(db, None, entry_id=ref, status="RESOLVED", note="Payment found", actor="Mae")
    db.refresh(row)
    assert row.status == "resolved" and row.resolved_by == "Mae" and row.assigned_to == "Joanna"
    assert row.ar_note == "Payment found" and row.resolved_at is not None


def test_the_status_api_takes_the_new_names(client, db):
    db.get(FeatureSwitch, "wave1.escalations").mode = "core"
    db.commit()
    ref = svc.escalate(
        db, actor="ai", client_id=CID, client_name="Z", channel="email", reason="r", summary="s"
    )
    for status in ("WAITING_FOR_CUSTOMER", "RESOLVED", "DONE"):
        r = client.post("/v1/escalations/status", json={"entry_id": ref, "status": status}, headers=H)
        assert r.status_code == 200, r.text


def _not_reached(db, minutes_ago=30):
    now = datetime.now(UTC)
    cyc = EngineCycle(start_at=now - timedelta(days=2), end_at=now + timedelta(days=5), status="open")
    db.add(cyc)
    db.flush()
    q = ReminderQueue(cycle_id=cyc.id, group_key=CID, kind="CALL", channel="voice", status="CALL_NOT_REACHED",
                      reason_code="SECOND_CALL_UNANSWERED", contact_number="09171234567")  # fmt: skip
    db.add(q)
    db.flush()
    for gap in (150, minutes_ago):
        at = now - timedelta(minutes=gap)
        db.add(ReminderAttempt(queue_id=q.id, channel="voice", provider="vapi", started_at=at, finished_at=at,
                               outcome="NOT_REACHED", error_code="customer-did-not-answer", dry_run=False))  # fmt: skip
    db.commit()
    return q


def test_two_unanswered_calls_are_a_follow_up_not_an_escalation(db):
    from app.domain.timeline import build_timeline, conversations

    q = _not_reached(db)
    tl = build_timeline(db, CID)
    follow = tl["now"]["call_followup"]
    assert follow["queue_id"] == q.id and len(follow["attempts"]) == 2
    assert tl["now"]["open_escalations"] == 0
    note = [e for e in tl["events"] if e["kind"] == "followup"]
    assert len(note) == 1 and note[0]["text"].startswith("Grace tried calling this customer twice")
    out = conversations(db)
    assert out["counts"]["followup"] == 1 and out["counts"]["escalated"] == 0
    assert [i["client_id"] for i in conversations(db, state="followup")["items"]] == [CID]


def test_ar_logs_a_manual_call(client, db):
    q = _not_reached(db)
    r = client.post(f"/v1/clients/{CID}/manual-call",
                    json={"outcome": "promised", "note": "Will pay Friday", "promise_date": "2026-12-18"}, headers=H)  # fmt: skip
    assert r.status_code == 201, r.text
    m = db.scalar(select(ClientMessage).where(ClientMessage.client_id == CID))
    assert (m.channel, m.direction, m.author, m.sent_by, m.subject) == (
        "voice",
        "out",
        "ar",
        "Joanna",
        "Manual call",
    )
    assert "Promised to pay by 2026-12-18" in m.body and "Will pay Friday" in m.body
    assert db.scalar(select(Promise.promise_date).where(Promise.client_id == CID)).isoformat() == "2026-12-18"
    from app.domain.timeline import build_timeline

    assert build_timeline(db, CID)["now"]["call_followup"] is None  # AR reached them: the follow-up is done
    assert db.get(ReminderQueue, q.id).status == "CALL_NOT_REACHED"  # the engine's own record is untouched
    bad = client.post(f"/v1/clients/{CID}/manual-call", json={"outcome": "promised"}, headers=H)
    assert bad.status_code == 422


@pytest.mark.parametrize("outcome", ["talked", "no_answer"])
def test_manual_call_outcomes(client, db, outcome):
    r = client.post(f"/v1/clients/{CID}/manual-call", json={"outcome": outcome}, headers=H)
    assert r.status_code == 201
    assert db.scalar(select(Promise.id)) is None


def test_migration_closes_old_not_reached_escalations_and_keeps_them(db, migrated_db):
    import os
    import subprocess
    import sys

    from tests.conftest import CORE_DIR

    for ref, reason, status in (
        ("N1", "Not reached by phone today (call and retry)", "open"),
        ("N2", "not reached by phone", "in_progress"),
        ("D1", "Disputes 29092", "open"),
    ):
        db.add(Escalation(ref=ref, client_id=CID, company_key="zoho form test account", client_name="Z",
                          channel="voice", reason=reason, status=status))  # fmt: skip
    db.commit()
    db.close()
    env = {**os.environ, "DATABASE_URL": migrated_db}
    for args in (["downgrade", "0028"], ["upgrade", "head"]):
        subprocess.run(
            [sys.executable, "-m", "alembic", *args], cwd=CORE_DIR, env=env, check=True, capture_output=True
        )
    rows = {e.ref: e for e in db.scalars(select(Escalation))}
    assert len(rows) == 3  # nothing deleted
    for ref in ("N1", "N2"):
        assert rows[ref].status == "resolved" and rows[ref].resolved_by == "system"
        assert "not an escalation" in rows[ref].ar_note and rows[ref].resolved_at is not None
    assert rows["D1"].status == "open"


def test_ar_marks_a_follow_up_done_without_a_call(client, db):
    """The client paid or answered by email: AR closes the follow-up with Done, and it stays closed (Prince, 16 Dec)."""
    from app.domain.timeline import build_timeline, conversations
    from app.models import ReminderEvent

    q = _not_reached(db)
    r = client.post(f"/v1/followups/{q.id}/done", json={"note": "Paid by bank transfer"}, headers=H)
    assert r.status_code == 200, r.text
    assert build_timeline(db, CID)["now"]["call_followup"] is None
    assert conversations(db)["counts"]["followup"] == 0
    ev = db.scalar(
        select(ReminderEvent).where(ReminderEvent.queue_id == q.id, ReminderEvent.event == "FOLLOWUP_DONE")
    )
    assert ev.actor == "Joanna" and ev.detail == {"note": "Paid by bank transfer"}
    assert db.get(ReminderQueue, q.id).status == "CALL_NOT_REACHED"  # the engine's own record is untouched
    assert client.post("/v1/followups/999999/done", json={}, headers=H).status_code == 404
