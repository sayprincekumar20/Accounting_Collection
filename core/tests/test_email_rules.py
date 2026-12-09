import base64

from sqlalchemy import select

from app.intake.gmail import agent_text, parse_message, run_intake, split_quote
from app.intake.threads import inbound_args, make_thread_lookup
from app.models import ClientMessage
from app.services import context as svc
from tests.test_context_api import CID


def raw(mid, sender, body, thread="T1", name="Owner"):
    data = base64.urlsafe_b64encode(body.encode()).decode()
    return {"id": mid, "threadId": thread, "payload": {"mimeType": "text/plain", "body": {"data": data},
            "headers": [{"name": "From", "value": f"{name} <{sender}>"}, {"name": "Subject", "value": "Re: overdue"},
                        {"name": "Message-ID", "value": f"<{mid}@mail>"},
                        {"name": "Date", "value": "Fri, 04 Dec 2026 10:00:00 +0800"}]}}  # fmt: skip


class Gmail:
    def __init__(self, *raws):
        self.m = {r["id"]: parse_message(r) for r in raws}

    def recent_ids(self, h, n):
        return list(self.m)

    def message(self, i):
        return self.m[i]


CLIENTS = [{"client_id": CID, "client_name": "ACME", "email": "owner@acme.ph"}]


def go(*raws, lookup=None):
    seen = []
    out = run_intake(Gmail(*raws), clients=CLIENTS, own_address="grace@rareglobalfood.com", thread_lookup=lookup,
                     handle=lambda c, m: seen.append(m) or (type("D", (), {"id": 1, "client_id": CID, "status": "draft"})(), False))  # fmt: skip
    return out, seen


def test_our_own_staff_are_never_answered():
    out, seen = go(raw("a", "jane@rareglobalfood.com", "please check"))
    assert out["skipped"] == {"our own staff": 1} and seen == []


def test_a_forward_of_our_own_email_with_nothing_new_is_ignored():
    body = "FYI\n\n---------- Forwarded message ---------\nFrom: Grace <grace@rareglobalfood.com>\nSubject: reminder"
    out, _ = go(raw("a", "owner@acme.ph", body))
    assert out["skipped"] == {"forward of our own email": 1}


def test_a_real_reply_that_also_quotes_our_email_is_answered():
    body = "We will pay friday\n\nOn Fri, Dec 4, 2026 Grace <grace@rareglobalfood.com> wrote:\n> overdue balance reminder"
    out, seen = go(raw("a", "owner@acme.ph", body))
    assert (
        out["answered"] == 1
        and seen[0]["text"] == "We will pay friday"
        and "overdue balance" in seen[0]["quoted"]
    )


def test_the_agent_reads_new_text_and_marks_history_as_context_only():
    text = agent_text("owner@acme.ph", "Owner", "We will pay friday", "> old reminder")
    assert text.startswith(
        "FROM: Owner <owner@acme.ph>\n\nNEW MESSAGE (written now by the sender):\nWe will pay friday"
    )
    assert "EARLIER MESSAGES QUOTED BELOW IT (context only" in text and "> old reminder" in text
    assert split_quote("hello")[1] == ""


def test_a_sender_from_another_address_is_found_through_the_reminder_thread(db):
    svc.add_message(db, actor="t", client_id=CID, data={"channel": "email", "direction": "out", "body": "reminder",
                    "external_id": "r1", "thread_id": "T9", "source": "reminder"})  # fmt: skip
    lookup = make_thread_lookup(db)
    assert lookup("T9") == (CID, True) and lookup("nope") == (None, False)
    out, seen = go(
        raw("a", "colleague@gmail.com", "this is for ACME, paying friday", thread="T9"), lookup=lookup
    )
    assert out["answered"] == 1 and seen[0]["reminder_thread"] is True


def test_only_a_reminder_thread_lets_the_agent_answer():
    client = {"client_id": CID}
    base = {
        "id": "m",
        "from": "owner@acme.ph",
        "text": "hi",
        "subject": "s",
        "thread_id": "T",
        "occurred_at": None,
    }
    assert inbound_args(client, {**base, "reminder_thread": True})["silent"] is False
    assert inbound_args(client, {**base, "reminder_thread": False})["silent"] is True
    test = {"client_id": "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"}
    assert inbound_args(test, {**base, "reminder_thread": False})["silent"] is False


def test_the_thread_is_stored_with_the_message(db):
    svc.add_message(db, actor="t", client_id=CID, data={"channel": "email", "direction": "in", "body": "x",
                    "external_id": "e1", "thread_id": "T5"})  # fmt: skip
    assert db.scalar(select(ClientMessage.thread_id).where(ClientMessage.external_id == "e1")) == "T5"
