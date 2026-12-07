"""Zoho allows 100 calls a minute: the backend keeps under it in one place, for every caller in the process."""

import httpx
import pytest

from app.config import Settings
from app.zoho_client import RateGate, ZohoClient, ZohoError


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept: list[float] = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def test_the_gate_never_lets_more_than_the_limit_through_in_a_rolling_minute():
    c = Clock()
    gate = RateGate(limit=5, window=60, clock=c.now, sleep=c.sleep)
    stamps = []
    for _ in range(12):
        gate.wait()
        stamps.append(c.t)
    for i, t in enumerate(stamps):
        assert len([x for x in stamps if t - 60 < x <= t]) <= 5, i
    assert c.t - 1000 >= 60  # 12 calls at 5 a minute cannot finish inside one minute


def test_calls_under_the_limit_are_not_delayed():
    c = Clock()
    gate = RateGate(limit=90, window=60, clock=c.now, sleep=c.sleep)
    for _ in range(90):
        gate.wait()
    assert c.slept == []


def make(handler, gate):
    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="c")
    return ZohoClient(s, httpx.Client(transport=httpx.MockTransport(handler)), gate=gate)


def test_a_429_is_waited_out_and_retried_not_failed():
    c = Clock()
    calls = {"n": 0}

    def handler(req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        calls["n"] += 1
        return (
            httpx.Response(429, headers={"Retry-After": "7"})
            if calls["n"] == 1
            else httpx.Response(200, json={"ok": 1})
        )

    z = make(handler, RateGate(90, 60, c.now, c.sleep))
    assert z._get("https://www.zohoapis.com/crm/v6/x", {}) == {"ok": 1}
    assert 7 in c.slept


def test_a_429_that_never_clears_gives_up_with_a_clear_error():
    c = Clock()

    def handler(req):
        if req.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return httpx.Response(429)

    z = make(handler, RateGate(90, 60, c.now, c.sleep))
    with pytest.raises(ZohoError, match="rate limit"):
        z._get("https://www.zohoapis.com/crm/v6/x", {})


def test_the_token_request_is_counted_and_shared_between_clients():
    ZohoClient._shared_token.clear()
    c = Clock()
    gate = RateGate(90, 60, c.now, c.sleep)
    tokens = {"n": 0}

    def handler(req):
        if req.url.path.endswith("/token"):
            tokens["n"] += 1
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return httpx.Response(200, json={})

    make(handler, gate)._get("https://www.zohoapis.com/a", {})
    make(handler, gate)._get("https://www.zohoapis.com/b", {})
    assert tokens["n"] == 1  # Zoho also limits token refreshes: one is reused by every client
    ZohoClient._shared_token.clear()
