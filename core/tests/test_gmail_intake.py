import base64

import httpx
import pytest

from app.config import Settings
from app.intake.gmail import GmailClient, GmailError, parse_message, run_intake, strip_quote


def b64(t):
    return base64.urlsafe_b64encode(t.encode()).decode().rstrip("=")


def raw(mid, sender, body, extra=None, mime="text/plain"):
    headers = [
        {"name": "From", "value": f"X <{sender}>"},
        {"name": "Subject", "value": "Re: reminder"},
        {"name": "Date", "value": "Fri, 04 Dec 2026 10:00:00 +0800"},
    ] + (extra or [])
    return {
        "id": mid,
        "threadId": "t1",
        "payload": {"headers": headers, "mimeType": mime, "body": {"data": b64(body)}},
    }


class FakeGmail:
    def __init__(self, msgs):
        self.msgs = {m["id"]: parse_message(m) for m in msgs}

    def recent_ids(self, since_hours, limit):
        return list(self.msgs)

    def message(self, mid):
        return self.msgs[mid]


CLIENTS = [{"client_id": "ACME___ap@acme.ph", "client_name": "ACME", "email": "owner@acme.ph"}]


class Draft:
    id, client_id, status = 1, "ACME___ap@acme.ph", "draft"


def handler(seen, dup=False):
    def h(client, msg):
        seen.append((client["client_id"], msg["text"]))
        return Draft(), dup

    return h


def test_only_known_clients_get_an_answer_and_quotes_are_cut():
    seen = []
    g = FakeGmail(
        [
            raw("1", "ap@acme.ph", "We pay Friday\n\nOn Thu, 3 Dec 2026, Rare wrote:\n> old"),
            raw("2", "owner@ACME.ph", "hello"),
            raw("3", "stranger@x.com", "hi"),
        ]
    )
    out = run_intake(g, clients=CLIENTS, handle=handler(seen), own_address="collections@rare.ph")
    assert out["answered"] == 2 and out["skipped"] == {"not from a known client": 1}
    assert seen[0][1] == "We pay Friday"


def test_own_automatic_and_empty_mail_is_skipped():
    g = FakeGmail(
        [
            raw("1", "collections@rare.ph", "x"),
            raw("2", "ap@acme.ph", "away", [{"name": "Auto-Submitted", "value": "auto-replied"}]),
            raw("3", "noreply@acme.ph", "x"),
            raw("4", "ap@acme.ph", "> only quoted"),
        ]
    )
    out = run_intake(g, clients=CLIENTS, handle=handler([]), own_address="collections@rare.ph")
    assert out["answered"] == 0 and sum(out["skipped"].values()) == 4


def test_dry_run_answers_nothing_and_duplicates_are_counted():
    g = FakeGmail([raw("1", "ap@acme.ph", "hi")])
    seen = []
    assert (
        run_intake(g, clients=CLIENTS, handle=handler(seen), own_address="a@b.c", dry_run=True)["answered"]
        == 1
        and not seen
    )
    assert (
        run_intake(g, clients=CLIENTS, handle=handler(seen, dup=True), own_address="a@b.c")["duplicates"] == 1
    )


def test_html_only_mail_is_read_as_text():
    m = parse_message(raw("1", "ap@acme.ph", "<p>We <b>pay</b> Friday</p>", mime="text/html"))
    assert m["text"] == "We pay Friday"


def test_strip_quote_keeps_new_text_only():
    assert strip_quote("Hi\nthanks\n> old\nmore old") == "Hi\nthanks"


def settings():
    return Settings(gmail_client_id="i", gmail_client_secret="s", gmail_refresh_token="r")


def test_client_reads_with_a_bearer_token_and_only_gets():
    calls = []

    def respond(req: httpx.Request):
        calls.append((req.method, req.url.path))
        if "token" in req.url.path:
            return httpx.Response(200, json={"access_token": "tok"})
        if req.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        return httpx.Response(200, json=raw("m1", "ap@acme.ph", "hi"))

    g = GmailClient(settings(), httpx.Client(transport=httpx.MockTransport(respond)))
    assert g.recent_ids(24, 10) == ["m1"] and g.message("m1")["text"] == "hi"
    assert all(m in ("GET", "POST") for m, _ in calls) and [c for c in calls if c[0] == "POST"] == [
        ("POST", "/token")
    ]


def test_a_wrong_token_or_scope_gives_a_clear_error():
    g = GmailClient(
        settings(),
        httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"error": "invalid_grant"}))
        ),
    )
    with pytest.raises(GmailError, match="refused"):
        g.recent_ids(24, 10)


def test_not_configured_is_reported():
    assert GmailClient(Settings()).configured() is False
