"""The real Vapi caller: built, but it can only ever act when the outbound lock is open AND it is fully configured.
All tests use a fake HTTP client: no call is ever placed."""

import pytest

from app.config import Settings
from app.engine.voice import ProviderCaller

VARS = {"greeting": "Hi Maria, this is Grace from Rare Global Food.", "client_id": "ACME___639171234567"}


class FakeHttp:
    def __init__(self, status=201, body=None):
        self.status, self.body, self.posts = status, {"id": "call_abc"} if body is None else body, []

    def post(self, url, **kw):
        self.posts.append((url, kw))
        status, body = self.status, self.body

        class R:
            status_code = status

            def json(self):
                return body

            def raise_for_status(self):
                if status >= 400:
                    import httpx

                    raise httpx.HTTPStatusError("boom", request=None, response=self)  # type: ignore[arg-type]

        return R()


def settings(**kw):
    base = dict(outbound_enabled=True, vapi_api_key="k", vapi_assistant_id="asst", vapi_phone_number_id="pn")
    return Settings(**(base | kw))


def place(caller, **kw):
    args = dict(
        to="09171234567", client_id="ACME___639171234567", client_name="Acme Foods Inc", person="Maria",
        amount=100.0, invoices=["1"], ref="7-1", variables=VARS,
    )  # fmt: skip
    return caller.place(**(args | kw))


def test_it_cannot_call_until_key_assistant_and_number_are_all_set():
    assert ProviderCaller(Settings()).can_call() is False
    assert ProviderCaller(settings(vapi_phone_number_id="")).can_call() is False
    assert ProviderCaller(settings()).can_call() is True


def test_the_outbound_lock_blocks_before_any_request():
    http = FakeHttp()
    res = place(ProviderCaller(settings(outbound_enabled=False), http=http))
    assert res.outcome == "BLOCKED" and res.error_code == "OUTBOUND_LOCKED" and http.posts == []


def test_an_unconfigured_caller_blocks_and_sends_nothing():
    http = FakeHttp()
    res = place(ProviderCaller(Settings(outbound_enabled=True), http=http))
    assert res.outcome == "BLOCKED" and res.error_code == "NO_VOICE_PROVIDER" and http.posts == []


def test_a_started_call_posts_the_n8n_payload_shape_and_returns_the_call_id():
    http = FakeHttp()
    res = place(ProviderCaller(settings(), http=http), client_name="A" * 60)
    url, kw = http.posts[0]
    assert url == "https://api.vapi.ai/call"
    assert kw["headers"]["Authorization"] == "Bearer k"
    body = kw["json"]
    assert body["assistantId"] == "asst" and body["phoneNumberId"] == "pn"
    assert body["customer"] == {"number": "+639171234567", "name": "A" * 40}
    assert body["assistantOverrides"]["variableValues"] == VARS
    assert (res.outcome, res.provider, res.call_id) == ("STARTED", "vapi", "call_abc")


def test_a_bad_phone_number_fails_without_a_request():
    http = FakeHttp()
    res = place(ProviderCaller(settings(), http=http), to="12345")
    assert res.outcome == "FAILED" and res.error_code == "BAD_NUMBER" and http.posts == []


def test_a_provider_error_is_a_failed_start_and_never_leaks_the_key():
    res = place(ProviderCaller(settings(), http=FakeHttp(status=400)))
    assert res.outcome == "FAILED" and res.error_code == "VAPI_400"
    assert "k" != (res.error_text or "").strip() and "Bearer" not in (res.error_text or "")


def test_a_response_without_an_id_is_a_failed_start():
    res = place(ProviderCaller(settings(), http=FakeHttp(body={})))
    assert res.outcome == "FAILED" and res.error_code == "NO_CALL_ID"


@pytest.mark.parametrize("field", ["vapi_api_key", "vapi_assistant_id", "vapi_phone_number_id"])
def test_each_missing_setting_alone_blocks(field):
    assert ProviderCaller(settings(**{field: ""})).can_call() is False
