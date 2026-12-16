"""Manual contacts from Clients -> Contact (Prince, 15 Dec 2026): sent now, by AR, for the ticked invoices, with a fresh
manual PDF; kept apart from the automation (never counted, retried, rebuilt or used as the approved PDF)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.config import Settings
from app.engine.control import set_control
from app.engine.delivery import SendResult, apply_receipt, reclaim_stuck, release_batch
from app.engine.voice import CallResult, apply_call_report, place_calls
from app.models import (
    EngineCycle,
    Escalation,
    FeatureSwitch,
    Promise,
    ReminderAttempt,
    ReminderQueue,
    Statement,
)
from app.services import manual_contact as mc
from app.storage import LocalStatementStore
from tests.fakes import FakeTables
from tests.test_approvals_api import CLIENT, clients_table

MNL = ZoneInfo("Asia/Manila")
WED_1PM = datetime(2026, 12, 16, 13, 0, tzinfo=MNL).astimezone(UTC)
WED_10PM = datetime(2026, 12, 16, 22, 0, tzinfo=MNL).astimezone(UTC)


class Sender:
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def send(self, *, channel, to, text, statement, ref, template_vars=None):
        self.calls.append({"channel": channel, "to": to, "text": text, "statement": statement})
        return (
            self.results.pop(0)
            if self.results
            else SendResult("SENT", "fake", provider_message_id=f"m{len(self.calls)}")
        )


class Caller:
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def place(self, **kw):
        self.calls.append(kw)
        return (
            self.results.pop(0)
            if self.results
            else CallResult("STARTED", "fake", call_id=f"c{len(self.calls)}")
        )


@pytest.fixture()
def world(db, tmp_path):
    row = clients_table()[0] | {"phone": "639171234567", "email": "ar@example.com", "contact_person": "Rishi",
                                "credit_limit": 2000.0, "credit_terms": "Net 30"}  # fmt: skip
    tables = FakeTables({"clients": [row]})
    store = LocalStatementStore(str(tmp_path))
    settings = Settings(outbound_enabled=True, statements_dir=str(tmp_path))
    switch = db.get(FeatureSwitch, "wave4.reminders")
    switch.mode = "core"
    db.commit()
    return db, tables, store, settings


def send(world, channel="sms", excluded=(), confirm=False, sender=None, caller=None, now=WED_1PM, who="Ana"):
    db, tables, store, settings = world
    return mc.send(
        db, settings, tables, store, client_id=CLIENT, channel=channel, excluded=list(excluded), requested_by=who,
        confirmed_warnings=confirm, sender=sender or Sender(), caller=caller or Caller(), now=now,
    )  # fmt: skip


def manual_rows(db):
    return db.scalars(select(ReminderQueue).where(ReminderQueue.manual.is_(True))).all()


# What AR reviews


def test_the_review_lists_every_open_invoice_ticked_by_default_with_the_total(world):
    db, tables, *_ = world
    out = mc.preview(db, tables, CLIENT, [], WED_1PM)
    assert [i["number"] for i in out["invoices"]] and all(i["selected"] for i in out["invoices"])
    assert out["total"] == 311.12 and out["warnings"] == []
    out = mc.preview(db, tables, CLIENT, ["ONGOING TEST"], WED_1PM)
    assert out["total"] == 11.12
    assert [i["number"] for i in out["invoices"] if not i["selected"]] == ["ONGOING TEST"]


def test_an_open_promise_and_an_escalation_are_warned_and_must_be_confirmed(world):
    db = world[0]
    db.add(Promise(client_id=CLIENT, company_key="zoho form test account", promise_date=date(2026, 12, 24),
                   reason="payment_promise", status="open"))  # fmt: skip
    db.add(Escalation(client_id=CLIENT, company_key="zoho form test account", client_name="ZOHO FORM TEST ACCOUNT",
                      channel="sms", reason="Client disputes an invoice", status="open", ref="E-1"))  # fmt: skip
    db.commit()
    kinds = [w["kind"] for w in mc.preview(db, world[1], CLIENT, [], WED_1PM)["warnings"]]
    assert kinds == ["promise", "escalation"]
    sender = Sender()
    with pytest.raises(mc.ManualRefused) as exc:
        send(world, sender=sender)
    assert exc.value.code == "CONFIRM_WARNINGS" and sender.calls == [] and manual_rows(db) == []
    assert send(world, sender=sender, confirm=True)["result"] == "SENT"
    assert db.scalars(select(Promise)).one().status == "open"  # the promise stays


def test_a_resolved_escalation_is_not_warned_about(world):
    db = world[0]
    db.add(Escalation(client_id=CLIENT, company_key="zoho form test account", client_name="ZOHO FORM TEST ACCOUNT",
                      channel="sms", reason="Half payment offer", status="resolved", ref="E-2"))  # fmt: skip
    db.commit()
    assert mc.preview(db, world[1], CLIENT, [], WED_1PM)["warnings"] == []
    assert send(world, sender=Sender())["result"] == "SENT"  # no confirmation needed


# Sending


def test_a_manual_text_goes_out_now_for_the_ticked_invoices_and_records_who(world):
    db = world[0]
    sender = Sender()
    out = send(world, channel="viber", excluded=["ONGOING TEST"])
    assert out["result"] == "SENT" and out["invoices"] == ["TEst", "test sampleee"] and out["total"] == 11.12
    del sender
    row = manual_rows(db)[0]
    assert (row.kind, row.channel, row.status, row.requested_by) == ("TEXT", "viber", "SENT", "Ana")
    att = db.scalars(select(ReminderAttempt).where(ReminderAttempt.queue_id == row.id)).one()
    assert "ONGOING TEST" not in att.message_text


def test_the_manual_pdf_is_fresh_dated_today_and_never_replaces_the_approved_one(world, client):
    db = world[0]
    approved = Statement(client_id=CLIENT, company_key="zoho form test account", client_name="ZOHO FORM TEST ACCOUNT",
                         version=1, content_hash="h", file_key="k", size_bytes=1, invoice_numbers=["TEst"], overdue="10.00",
                         current="-", total="10.00", as_of="12/11/2026", confirmed_by="AR", source="approval",
                         confirmed_at=WED_1PM - timedelta(days=5))  # fmt: skip
    db.add(approved)
    db.commit()
    sender = Sender()
    send(world, channel="email", sender=sender)
    manual = db.scalars(select(Statement).where(Statement.source == "manual")).one()
    assert (manual.as_of, manual.version, manual.confirmed_by) == ("12/16/2026", 2, "Ana")
    assert sender.calls[0]["statement"].statement_id == manual.id
    latest = client.get("/v1/statements/latest").json()["items"][0]
    assert latest["id"] == approved.id  # the approved PDF is still the one the automation sends


def test_a_failed_manual_text_is_not_retried_and_no_other_channel_is_tried(world):
    db, _, _, settings = world
    send(world, channel="viber", sender=Sender(SendResult("RETRY", "fake", error_code="HTTP_503")))
    row = manual_rows(db)[0]
    assert row.status == "FAILED" and row.channel == "viber" and row.scheduled_for is None
    assert release_batch(db, settings, WED_1PM + timedelta(hours=2), real_sender=Sender())["sent"] == 0


def test_a_failed_receipt_on_a_manual_text_does_not_fall_back(world):
    db, _, _, settings = world
    send(world, channel="sms")
    assert apply_receipt(db, settings, "m1", "failed", WED_1PM, reason="30008") == "FAILED"
    row = manual_rows(db)[0]
    assert (row.status, row.channel) == ("FAILED", "sms")


def test_a_manual_call_not_reached_is_not_called_again_by_itself(world):
    db, _, _, settings = world
    caller = Caller()
    assert send(world, channel="voice", caller=caller)["result"] == "STARTED"
    assert caller.calls[0]["variables"]["trigger_source"] == "MANUAL"
    assert caller.calls[0]["variables"]["credit_limit"] == "PHP 2,000.00"
    assert caller.calls[0]["variables"]["credit_terms"] == "Net 30"
    apply_call_report(
        db, settings, call_id="c1", ended_reason="customer-did-not-answer", transcript="", now=WED_1PM
    )
    row = manual_rows(db)[0]
    assert row.status == "CALL_NOT_REACHED" and row.scheduled_for is None
    assert place_calls(db, settings, WED_1PM + timedelta(hours=3), real_caller=caller)["placed"] == 0
    assert len(caller.calls) == 1


def test_a_stuck_manual_row_is_never_handed_back_to_the_automation(world):
    db = world[0]
    send(world, channel="sms", sender=Sender(SendResult("BLOCKED", "fake", error_code="X")))
    row = manual_rows(db)[0]
    row.status, row.claimed_at = "PROCESSING", WED_1PM - timedelta(hours=2)
    db.commit()
    reclaim_stuck(db, WED_1PM)
    assert manual_rows(db)[0].status == "FAILED"


# Guards


def test_a_manual_call_or_text_can_be_made_at_any_time(world):
    """Manual contacts follow no schedule or calling hours (Prince, 15 Dec): 10 PM on a Wednesday, and a Sunday."""
    caller = Caller()
    assert send(world, channel="voice", caller=caller, now=WED_10PM)["result"] == "STARTED"
    sunday = datetime(2026, 12, 20, 21, 0, tzinfo=MNL).astimezone(UTC)
    assert send(world, channel="voice", caller=caller, now=sunday)["result"] == "STARTED"
    assert send(world, channel="sms", now=sunday)["result"] == "SENT"
    assert len(caller.calls) == 2
    assert mc.preview(world[0], world[1], CLIENT, [], sunday)["can_call_now"] is True


def test_the_kill_switch_and_the_live_switch_stop_manual_contacts(world):
    db, tables, store, settings = world
    set_control(db, key="kill_all", on=True, reason="test", actor="Prince")
    with pytest.raises(mc.ManualRefused) as exc:
        send(world)
    assert exc.value.code == "KILL_ALL"
    set_control(db, key="kill_all", on=False, reason="test", actor="Prince")
    locked = (db, tables, store, Settings(outbound_enabled=False, statements_dir=settings.statements_dir))
    with pytest.raises(mc.ManualRefused) as exc:
        send(locked)
    assert exc.value.code == "OUTBOUND_LOCKED" and manual_rows(db) == []


def test_nothing_is_sent_without_a_ticked_invoice_or_a_name(world):
    with pytest.raises(mc.ManualRefused) as exc:
        send(world, excluded=["TEst", "test sampleee", "ONGOING TEST"])
    assert exc.value.code == "NO_INVOICE"
    with pytest.raises(mc.ManualRefused) as exc:
        send(world, who=" ")
    assert exc.value.code == "NO_NAME"


# Separation from the automation


def test_manual_contacts_do_not_take_the_automations_place_in_the_week(world):
    """Several manual texts and calls this week, then the automation's own TEXT and CALL for the same client."""
    db = world[0]
    send(world, channel="sms")
    send(world, channel="viber")
    send(world, channel="voice")
    cycle = db.scalar(select(EngineCycle))
    for kind in ("TEXT", "CALL"):
        db.add(ReminderQueue(cycle_id=cycle.id, group_key=CLIENT, kind=kind, channel="sms", status="PENDING"))
    db.commit()  # the one-per-week rule only holds for the automation's rows
    auto = db.scalars(select(ReminderQueue).where(ReminderQueue.manual.is_(False))).all()
    assert sorted(r.kind for r in auto) == ["CALL", "TEXT"] and len(manual_rows(db)) == 3


def test_the_queue_page_and_the_weekly_counts_leave_manual_contacts_out(world, client):
    send(world, channel="sms")
    assert client.get("/v1/engine/queue").json()["rows"] == []
    assert client.get("/v1/compat/queue").json()["queue"] == []


def test_the_api_records_the_acting_user_and_answers_why_nothing_was_sent(world, client):
    from app.api import manual_contact as api

    db, tables, store, settings = world
    client.app.dependency_overrides[api.get_manual_tables] = lambda: tables
    client.app.dependency_overrides[api.get_manual_store] = lambda: store
    client.app.dependency_overrides[api.get_manual_sender] = lambda: Sender()
    client.app.dependency_overrides[api.get_manual_caller] = lambda: Caller()
    from app.config import get_settings

    client.app.dependency_overrides[get_settings] = lambda: settings
    path = f"/v1/clients/{CLIENT}/manual-contact"
    assert client.post(f"{path}/preview", json={}).json()["total"] == 311.12
    assert client.post(path, json={"channel": "sms"}).status_code == 400  # no X-Acting-User
    r = client.post(path, json={"channel": "fax"}, headers={"X-Acting-User": "Ana"})
    assert r.status_code == 422
    r = client.post(path, json={"channel": "sms"}, headers={"X-Acting-User": "Ana"})
    assert r.status_code == 200 and manual_rows(db)[0].requested_by == "Ana"
    r = client.post(path, json={"channel": "sms", "excluded_invoices": ["TEst", "test sampleee", "ONGOING TEST"]},
                    headers={"X-Acting-User": "Ana"})  # fmt: skip
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NO_INVOICE"


def test_the_timeline_shows_the_manual_contact_as_ars_with_invoices_and_result(world, client):
    send(world, channel="sms", excluded=["ONGOING TEST"])
    events = client.get(f"/v1/clients/{CLIENT}/timeline").json()["events"]
    mine = [e for e in events if e["detail"].get("manual")]
    assert len(mine) == 1
    e = mine[0]
    assert (e["author"], e["channel"], e["status"], e["detail"]["sent_by"]) == ("ar", "sms", "sent", "Ana")
    assert e["detail"]["invoices"] == ["TEst", "test sampleee"]


# Cancel promise


def test_ar_can_cancel_a_wrong_promise_and_it_is_kept_as_cancelled(world, client):
    db = world[0]
    p = Promise(client_id=CLIENT, company_key="zoho form test account", promise_date=date(2026, 12, 24),
                reason="payment_promise", status="open")  # fmt: skip
    db.add(p)
    db.commit()
    assert client.post(f"/v1/promises/{p.id}/cancel").status_code == 400  # who cancels is required
    r = client.post(f"/v1/promises/{p.id}/cancel", headers={"X-Acting-User": "Ana"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert client.post(f"/v1/promises/{p.id}/cancel", headers={"X-Acting-User": "Ana"}).status_code == 409
    assert client.post("/v1/promises/99999/cancel", headers={"X-Acting-User": "Ana"}).status_code == 404


def test_a_manual_pdf_and_an_approved_pdf_of_the_same_invoices_on_the_same_day_stay_two_pdfs(world):
    """Approving after a manual send (or the reverse) on the same day must not reuse the other kind's PDF."""
    from app.services.statements import confirm_statement, current_statement

    db, tables, store, _ = world
    data = current_statement(tables, CLIENT, [], WED_1PM)
    manual, _ = confirm_statement(
        db, store, data, client_id=CLIENT, actor="Ana", now=WED_1PM, source="manual"
    )
    approved, made = confirm_statement(
        db, store, data, client_id=CLIENT, actor="AR", now=WED_1PM, source="approval"
    )
    assert made and approved.id != manual.id and approved.source == "approval"
    again, made = confirm_statement(
        db, store, data, client_id=CLIENT, actor="Ana", now=WED_1PM, source="manual"
    )
    assert not made and again.id == manual.id
    assert sorted(s.version for s in db.scalars(select(Statement))) == [1, 2]


def test_the_engine_queue_api_leaves_a_manual_row_out(world, client):
    db = world[0]
    send(world, channel="sms")
    cycle = db.scalar(select(EngineCycle))
    db.add(ReminderQueue(cycle_id=cycle.id, group_key="OTHER", kind="TEXT", channel="sms", status="PENDING"))
    db.commit()
    rows = client.get("/v1/engine/queue").json()["rows"]
    assert [r["group_key"] for r in rows] == ["OTHER"]


class Broken:
    def send(self, **kw):
        raise RuntimeError(
            "whatsapp: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_NUMBER must be set"
        )


def test_an_unexpected_error_while_sending_is_told_to_ar_and_leaves_no_row_stuck(world, client):
    """15/16 Dec: a manual WhatsApp answered only 'backend answered 500'. AR must see why, and nothing stays PROCESSING."""
    with pytest.raises(mc.ManualRefused) as exc:
        send(world, channel="whatsapp", sender=Broken())
    assert exc.value.code == "SEND_ERROR" and "TWILIO_ACCOUNT_SID" in str(exc.value)
    row = manual_rows(world[0])[0]
    assert row.status == "FAILED" and "TWILIO_ACCOUNT_SID" in row.reason


def test_a_missing_provider_setting_is_a_failed_send_not_a_crash(monkeypatch):
    from app.engine.delivery import ProviderSender

    p = ProviderSender(Settings(outbound_enabled=True))

    def boom(*a, **k):
        raise RuntimeError("sms: TELERIVET_API_KEY, the project id and the route id must all be set")

    monkeypatch.setattr(p, "_dispatch", boom)
    res = p.send(channel="sms", to="639171234567", text="hi", statement=None, ref="r")
    assert (
        res.outcome == "FAILED"
        and res.error_code == "NOT_CONFIGURED"
        and "TELERIVET" in (res.error_text or "")
    )


def test_a_zoho_credit_limit_stored_as_a_decimal_does_not_break_the_send(world):
    """16 Dec: every manual text answered 500 after PR #103: the client row's credit limit is a Decimal from the
    database, which cannot be saved in the reminder's JSON snapshot."""
    from decimal import Decimal

    db, tables, store, settings = world
    tables.tables["clients"][0]["credit_limit"] = Decimal("2000.00")
    assert send(world, channel="sms")["result"] == "SENT"
    assert manual_rows(db)[0].invoice_snapshot["credit_limit"] == 2000.0


def test_any_other_error_reaches_ar_with_its_reason(world, client, monkeypatch):
    from app.api import manual_contact as api
    from app.config import get_settings

    db, tables, store, settings = world
    client.app.dependency_overrides[api.get_manual_tables] = lambda: tables
    client.app.dependency_overrides[api.get_manual_store] = lambda: store
    client.app.dependency_overrides[get_settings] = lambda: settings

    def boom(*a, **k):
        raise TypeError("Object of type Decimal is not JSON serializable")

    monkeypatch.setattr(mc, "_snapshot", boom)
    r = client.post(
        f"/v1/clients/{CLIENT}/manual-contact", json={"channel": "sms"}, headers={"X-Acting-User": "Ana"}
    )
    assert r.status_code == 500 and "Decimal" in r.json()["detail"]["message"]


# 16 Dec: reminder emails were never remembered as reminder threads, so the AI Reply Agent treated every client's email
# reply as "not a reminder thread" and stayed silent. And the Messages SMS / Viber / WhatsApp tabs only listed a client
# whose very last message was on that channel.


def test_a_sent_reminder_email_marks_its_gmail_thread_as_a_reminder_thread(world):
    from app.intake.threads import make_thread_lookup

    db = world[0]
    sender = Sender(SendResult("SENT", "gmail", provider_message_id="g1", thread_id="T-77"))
    send(world, channel="email", sender=sender)
    client_id, is_reminder = make_thread_lookup(db)("T-77")
    assert client_id == CLIENT and is_reminder


def test_the_thread_note_does_not_show_twice_in_the_conversation(world, client):
    sender = Sender(SendResult("SENT", "gmail", provider_message_id="g1", thread_id="T-77"))
    send(world, channel="email", sender=sender)
    events = client.get(f"/v1/clients/{CLIENT}/timeline").json()["events"]
    assert len([e for e in events if e["channel"] == "email" and e["author"] != "system"]) == 1


def test_a_channel_tab_lists_the_client_even_when_its_last_message_was_on_another_channel(world, client):
    send(world, channel="sms")
    send(
        world,
        channel="email",
        sender=Sender(SendResult("SENT", "gmail", provider_message_id="g1", thread_id="T-1")),
    )
    sms = client.get("/v1/conversations", params={"channel": "sms"}).json()["items"]
    assert [i["client_id"] for i in sms] == [CLIENT] and sms[0]["last"]["channel"] == "sms"
    assert client.get("/v1/conversations", params={"channel": "viber"}).json()["items"] == []
