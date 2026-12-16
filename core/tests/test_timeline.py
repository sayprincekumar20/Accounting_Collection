"""One client's conversation from the backend's own record, matched by company (never by phone or name)."""

from datetime import UTC, date, datetime, timedelta

from app.domain.timeline import build_timeline, conversations
from app.models import (
    ClientMessage,
    EngineCycle,
    Escalation,
    Promise,
    ReminderAttempt,
    ReminderQueue,
    ReplyDraft,
    Statement,
)

T0 = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)
ZOHO = "ZOHO FORM TEST ACCOUNT___pk@x.co"
CAVA = "Cavallino Inc.___0917"  # shares the test phone with ZOHO; must never appear in ZOHO's conversation


def msg(db, cid, direction, body, minutes, channel="email", author=None, source="live"):
    db.add(ClientMessage(client_id=cid, company_key=cid.split("___")[0].lower(), channel=channel, direction=direction,
                         body=body, occurred_at=T0 + timedelta(minutes=minutes), cycle_start=T0, source=source,
                         author=author))  # fmt: skip


def reminder(
    db, cid, minutes, outcome="SENT", channel="viber", text="Hello, your balance is PHP 116.44", with_soa=True
):
    cyc = EngineCycle(start_at=T0 - timedelta(days=3), end_at=T0 + timedelta(days=4), status="open")
    db.add(cyc)
    db.flush()
    st = None
    if with_soa:
        st = Statement(client_id=cid, company_key=cid.split("___")[0].lower(), client_name="Z", version=3, content_hash="h",
                       file_key="k", size_bytes=1, overdue="1", current="0", total="1", as_of="2026-12-10",
                       confirmed_by="p")  # fmt: skip
        db.add(st)
        db.flush()
    q = ReminderQueue(cycle_id=cyc.id, group_key=cid, kind="TEXT", channel=channel, status="SENT",
                      statement_id=st.id if st else None)  # fmt: skip
    db.add(q)
    db.flush()
    at = T0 + timedelta(minutes=minutes)
    db.add(ReminderAttempt(queue_id=q.id, channel=channel, provider="telerivet", started_at=at, finished_at=at,
                           outcome=outcome, message_text=text, dry_run=False))  # fmt: skip


def kinds(tl):
    return [(e["kind"], e["author"]) for e in tl["events"]]


def test_only_the_clients_own_company_even_with_a_shared_phone(db):
    msg(db, ZOHO, "in", "We already paid this last week", 10)
    msg(
        db,
        CAVA,
        "out",
        "Hi Cavallino Inc., you have overdue invoice(s) totaling PHP 50,400.00",
        5,
        channel="sms",
    )
    db.commit()
    tl = build_timeline(db, ZOHO)
    assert [e["text"] for e in tl["events"]] == ["We already paid this last week"]


def test_every_kind_with_who_and_its_status(db):
    reminder(db, ZOHO, 0)
    msg(db, ZOHO, "in", "Please send the statement", 10)
    db.add(ReplyDraft(client_id=ZOHO, company_key="zoho form test account", channel="email", reply_text="Here it is",
                      status="draft", created_at=T0 + timedelta(minutes=11)))  # fmt: skip
    db.add(Promise(client_id=ZOHO, company_key="zoho form test account", promise_date=date(2026, 12, 17),
                   reason="payment_promise", channel="email", status="cancelled", created_at=T0 + timedelta(minutes=12)))  # fmt: skip
    db.add(Promise(client_id=ZOHO, company_key="zoho form test account", promise_date=date(2026, 12, 24),
                   reason="investigation_hold", channel="email", status="open", created_at=T0 + timedelta(minutes=13)))  # fmt: skip
    db.add(Escalation(ref="R1", client_id=ZOHO, company_key="zoho form test account", client_name="ZOHO", channel="email",
                      reason="Payment claim", status="resolved", ar_note="Checked with bank", created_at=T0 + timedelta(minutes=14),
                      resolved_at=T0 + timedelta(minutes=30)))  # fmt: skip
    msg(db, ZOHO, "out", "Hi dor", 40, author="ar")
    db.commit()
    tl = build_timeline(db, ZOHO)
    assert kinds(tl) == [
        ("reminder", "reminder"), ("client", "client"), ("ai_draft", "ai"), ("promise", "ai"), ("promise", "ai"),
        ("escalation", "ai"), ("ar", "ar"),
    ]  # fmt: skip
    ev = tl["events"]
    assert ev[0]["status"] == "sent" and ev[0]["detail"]["statement_version"] == 3
    assert (
        ev[2]["status"] == "held" and ev[3]["status"] == "cancelled"
    )  # AR answered after the draft and ev[4]["status"] == "hold"
    assert ev[5]["status"] == "resolved" and ev[5]["detail"]["ar_note"] == "Checked with bank"
    now = tl["now"]
    assert now["active_promise"] is None and now["holds"] == 1 and now["open_escalations"] == 0
    assert (
        now["drafts_waiting"] == 0 and now["waiting_since"] is None
    )  # AR answered after the client and the draft


def test_the_client_wrote_last_so_it_waits_for_an_answer(db):
    msg(db, ZOHO, "out", "Overdue balance reminder: PHP 116.44", 0, source="import")
    msg(db, ZOHO, "in", "Can I pay next week?", 20)
    db.commit()
    tl = build_timeline(db, ZOHO)
    assert kinds(tl) == [("reminder", "reminder"), ("client", "client")]
    assert tl["now"]["waiting_since"] == (T0 + timedelta(minutes=20)).isoformat()


def test_reminders_only_still_give_a_timeline_and_a_failed_send(db):
    reminder(db, ZOHO, 0, outcome="FAILED", with_soa=False)
    db.commit()
    tl = build_timeline(db, ZOHO)
    assert kinds(tl) == [("reminder", "reminder")] and tl["events"][0]["status"] == "failed"
    assert tl["now"]["last_failed_send"] is not None


def test_channel_filter_and_a_grace_call(db):
    msg(db, ZOHO, "in", "Will pay on Dec 24", 5, channel="voice", author="grace")
    msg(db, ZOHO, "in", "hello by email", 6)
    db.commit()
    tl = build_timeline(db, ZOHO, channel="voice")
    assert kinds(tl) == [("call", "grace")]


def test_conversations_one_row_per_company_with_counts(db):
    msg(db, ZOHO, "in", "first", 1)
    msg(db, "ZOHO FORM TEST ACCOUNT___0917", "in", "same company, other contact", 2, channel="sms")
    msg(db, CAVA, "out", "Hi Cavallino Inc., overdue", 3, channel="sms")
    db.add(ReplyDraft(client_id=CAVA, company_key="cavallino inc.", channel="sms", reply_text="x", status="draft",
                      created_at=T0 + timedelta(minutes=4)))  # fmt: skip
    db.commit()
    out = conversations(db)
    assert [i["company_key"] for i in out["items"]] == ["cavallino inc.", "zoho form test account"]
    zoho = out["items"][1]
    # waiting since the FIRST message nobody answered (the client wrote twice)
    assert (
        zoho["waiting_since"] == (T0 + timedelta(minutes=1)).isoformat() and zoho["last"]["channel"] == "sms"
    )
    assert out["counts"] == {
        "waiting": 1,
        "escalated": 0,
        "drafts": 1,
        "promised": 0,
        "failed": 0,
        "followup": 0,
    }
    assert [i["company_key"] for i in conversations(db, state="waiting")["items"]] == [
        "zoho form test account"
    ]


H = {"X-API-Key": "test-key", "X-Acting-User": "Joanna"}


def test_the_endpoints(client, db):
    msg(db, ZOHO, "in", "hello", 1)
    db.add(ReplyDraft(client_id=ZOHO, company_key="zoho form test account", channel="email", reply_text="Hi",
                      status="draft", created_at=T0 + timedelta(minutes=2)))  # fmt: skip
    db.commit()
    tl = client.get(f"/v1/clients/{ZOHO}/timeline", headers=H).json()
    assert [e["kind"] for e in tl["events"]] == ["client", "ai_draft"]
    rows = client.get("/v1/conversations?state=drafts", headers=H).json()
    assert rows["counts"]["drafts"] == 1 and rows["items"][0]["client_id"] == ZOHO
    assert client.get("/v1/conversations?state=nope", headers=H).status_code == 422
    draft_id = tl["events"][1]["detail"]["draft_id"]
    r = client.post(f"/v1/agent/drafts/{draft_id}/review", json={"status": "rejected"}, headers=H)
    assert r.status_code == 200
    d = db.get(ReplyDraft, draft_id)
    db.refresh(d)
    assert d.status == "rejected" and d.reviewed_by == "Joanna"
    assert client.post("/v1/agent/drafts/999/review", json={"status": "sent"}, headers=H).status_code == 404


def test_search_finds_message_text_and_says_what_matched(db):
    msg(db, ZOHO, "in", "Re: invoice 29092, we paid already", 1)
    msg(db, CAVA, "in", "Shangri-la order", 2)
    db.commit()
    out = conversations(db, q="29092")
    assert [i["company_key"] for i in out["items"]] == ["zoho form test account"]
    assert "29092" in out["items"][0]["match"]
    by_name = conversations(db, q="cavallino")["items"]
    assert [i["company_key"] for i in by_name] == ["cavallino inc."] and by_name[0]["match"] == ""


def test_email_events_carry_their_thread(db):
    db.add(ClientMessage(client_id=ZOHO, company_key="zoho form test account", channel="email", direction="in",
                         subject="SOA", body="hi", thread_id="t-9", occurred_at=T0, cycle_start=T0, source="live"))  # fmt: skip
    db.commit()
    assert build_timeline(db, ZOHO)["events"][0]["detail"]["thread_id"] == "t-9"


def test_not_reached_alerts_and_system_notices_are_not_escalations(db):
    def esc(ref, reason, status="open", channel="voice", cid=ZOHO):
        db.add(Escalation(ref=ref, client_id=cid, company_key=cid.split("___")[0].lower(), client_name="Z",
                          channel=channel, reason=reason, status=status, created_at=T0))  # fmt: skip

    esc("R1", "Payment claim", status="resolved", channel="email")
    esc("R2", "Not reached by phone (call and retry unanswered)")
    esc("R3", "Workflow failed: send step", channel="SYSTEM")
    msg(db, ZOHO, "out", "Overdue balance reminder", 1, source="import")
    db.commit()
    tl = build_timeline(db, ZOHO)
    assert tl["now"]["open_escalations"] == 0
    kinds_ = [(e["kind"], e["ref"]) for e in tl["events"]]
    assert ("escalation", "R1") in kinds_ and ("alert", "R2") in kinds_
    assert all(
        e["ref"] != "R3" for e in tl["events"]
    )  # a system notice is not part of a client's conversation
    alert = next(e for e in tl["events"] if e["ref"] == "R2")
    assert alert["author"] == "system" and alert["text"].startswith("Not reached by phone")
    assert conversations(db)["counts"]["escalated"] == 0


def test_a_sent_ai_draft_is_shown_once_as_the_ai_answer_not_again_as_a_draft(db):
    msg(db, ZOHO, "in", "what is my balance", 1, channel="sms")
    db.add(ReplyDraft(client_id=ZOHO, company_key="zoho form test account", channel="sms", reply_text="PHP 116.44",
                      status="sent", created_at=T0 + timedelta(minutes=2)))  # fmt: skip
    msg(db, ZOHO, "out", "PHP 116.44", 2, channel="sms", author="ai", source="agent")
    db.commit()
    assert kinds(build_timeline(db, ZOHO)) == [("client", "client"), ("ai", "ai")]


def test_a_draft_left_waiting_after_a_later_answer_on_its_channel_is_no_longer_to_review(db):
    msg(db, ZOHO, "in", "balance?", 1, channel="sms")
    db.add(ReplyDraft(client_id=ZOHO, company_key="zoho form test account", channel="sms", reply_text="old",
                      status="draft", created_at=T0 + timedelta(minutes=2)))  # fmt: skip
    db.add(ReplyDraft(client_id=ZOHO, company_key="zoho form test account", channel="whatsapp", reply_text="wa",
                      status="draft", created_at=T0 + timedelta(minutes=2)))  # fmt: skip
    msg(db, ZOHO, "out", "PHP 116.44", 5, channel="sms", author="ai", source="agent")
    db.commit()
    tl = build_timeline(db, ZOHO)
    drafts = {e["channel"]: e["status"] for e in tl["events"] if e["kind"] == "ai_draft"}
    assert drafts == {
        "sms": "held",
        "whatsapp": "waiting",
    }  # answered later on SMS; nothing later on WhatsApp
    assert tl["now"]["drafts_waiting"] == 1
