"""The reading client only reads, only allowed Purchases paths, always through the gate. The one place that can change
Zoho Books is zoho_bill_writer.py (draft bills), checked in test_bill_writes.py."""

import ast
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.zoho_books import READ_PATHS, ZohoBooksClient, ZohoBooksError
from app.zoho_gate import ZohoBudgetExhausted

APP = Path(__file__).resolve().parent.parent / "app"


class FakeGate:
    def __init__(self, refuse=False):
        self.calls, self.refuse, self.slept = [], refuse, []

    def wait(self, priority="essential"):
        if self.refuse:
            raise ZohoBudgetExhausted("used up")
        self.calls.append(priority)

    def sleep(self, s):
        self.slept.append(s)


def settings():
    return Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="r-books-test")


def make(handler, gate):
    ZohoBooksClient._token.clear()
    return ZohoBooksClient(settings(), gate, httpx.Client(transport=httpx.MockTransport(handler)))


def ok(seen):
    def handler(req):
        seen.append((req.method, req.url.path))
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return httpx.Response(
            200, json={"code": 0, "bills": [{"bill_id": "1"}], "page_context": {"has_more_page": False}}
        )

    return handler


def test_no_code_in_the_service_sends_anything_but_get_to_zoho():
    """Only the token refresh may POST; no put/patch/delete/post anywhere else in app/ but the bill writer."""
    for f in APP.rglob("*.py"):
        if f.name == "zoho_bill_writer.py":
            continue
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in {
                "post",
                "put",
                "patch",
                "delete",
                "request",
                "stream",
            }:
                if isinstance(node.value, ast.Attribute) and node.value.attr == "http":
                    assert f.name == "zoho_books.py" and node.attr == "post", f"{f.name}: http.{node.attr}"


def test_only_one_post_exists_and_it_is_the_token_refresh():
    src = (APP / "zoho_books.py").read_text()
    assert src.count("self.http.post(") == 1
    assert "/oauth/v2/token" in src


def test_reads_go_through_the_gate_and_carry_the_organisation(monkeypatch):
    seen, gate = [], FakeGate()
    c = make(ok(seen), gate)
    body = c.get("bills", {"filter_by": "Status.All"}, priority="essential")
    assert body["bills"][0]["bill_id"] == "1"
    assert seen == [("POST", "/oauth/v2/token"), ("GET", "/books/v3/bills")]
    assert gate.calls == ["essential", "essential"]
    assert c.calls == 2


@pytest.mark.parametrize(
    "path", ["invoices", "customerpayments", "journals", "bankaccounts", "../bills", "bills/../invoices"]
)
def test_paths_outside_purchases_are_refused_without_calling_zoho(path):
    seen = []
    c = make(ok(seen), FakeGate())
    with pytest.raises(ZohoBooksError):
        c.get(path)
    assert seen == []


def test_allowed_paths_are_purchases_only():
    assert READ_PATHS == {
        "contacts", "items", "chartofaccounts", "settings", "purchaseorders", "purchasereceives", "bills", "expenses",
        "recurringexpenses", "recurringbills", "vendorpayments", "vendorcredits",
    }  # fmt: skip


def test_a_used_up_budget_stops_the_call_before_zoho_is_reached():
    seen = []
    c = make(ok(seen), FakeGate(refuse=True))
    with pytest.raises(ZohoBooksError, match="budget"):
        c.get("bills")
    assert seen == []


def test_pages_stop_when_zoho_says_there_are_no_more():
    pages = {1: True, 2: False}

    def handler(req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        p = int(req.url.params["page"])
        assert req.url.params["per_page"] == "200"
        return httpx.Response(
            200, json={"code": 0, "bills": [{"n": p}], "page_context": {"has_more_page": pages[p]}}
        )

    c = make(handler, FakeGate())
    assert [p for p, _ in c.pages("bills", "bills")] == [1, 2]


def test_a_zoho_429_is_waited_out():
    n = {"i": 0}

    def handler(req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        n["i"] += 1
        if n["i"] == 1:
            return httpx.Response(429, headers={"Retry-After": "5"})
        return httpx.Response(200, json={"code": 0})

    gate = FakeGate()
    make(handler, gate).get("bills")
    assert gate.slept == [5.0]


def test_without_a_key_the_client_cannot_be_made():
    with pytest.raises(ZohoBooksError):
        ZohoBooksClient(Settings(zoho_client_id=""), FakeGate())


def test_an_unreachable_gate_stops_the_call_with_a_clear_message():
    from sqlalchemy.exc import OperationalError

    class DownGate(FakeGate):
        def wait(self, priority="essential"):
            raise OperationalError(
                "connect", {}, Exception('password authentication failed for user "zoho_gate"')
            )

    seen = []
    c = make(ok(seen), DownGate())
    with pytest.raises(ZohoBooksError, match="Zoho gate unavailable .*password authentication failed"):
        c.get("bills")
    assert seen == []
