"""Provider health probes: read-only questions to each provider, answered as dashboard findings. No message is ever sent."""

from datetime import UTC, datetime

import httpx

from app.config import Settings
from app.senders.probes import build_probes

NOW = datetime(2026, 12, 9, 4, 0, tzinfo=UTC)


class R:
    def __init__(self, status=200, body=None):
        self.status_code, self._b = status, body or {}

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("x", request=None, response=self)  # type: ignore[arg-type]


class Http:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _hit(self, method, url, **kw):
        self.calls.append((method, url))
        for needle, resp in self.routes.items():
            if needle in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp
        return R(200, {})

    def get(self, url, **kw):
        return self._hit("GET", url, **kw)

    def post(self, url, **kw):
        return self._hit("POST", url, **kw)


def settings(**kw):
    base = dict(
        telerivet_api_key="k", telerivet_project_id="PJ1", telerivet_sms_phone_id="PH1", twilio_account_sid="AC1",
        whatsapp_auth_token="t", vapi_api_key="v", vapi_assistant_id="as1",
        gmail_client_id="c", gmail_client_secret="s", gmail_refresh_token="r", gmail_business_email="a@x.ph",
    )  # fmt: skip
    return Settings(**(base | kw))


def run(http, **kw):
    out = {}
    for name, probe in build_probes(settings(**kw), http=http):
        out[name] = probe(NOW)
    return out


def healthy():
    return Http({
        "phones/PH1": R(200, {"last_active_time": int(NOW.timestamp()) - 60, "send_paused": False}),
        "Balance.json": R(200, {"balance": "25.40", "currency": "USD"}),
        "api.vapi.ai/assistant/as1": R(200, {"id": "as1"}),
        "oauth2.googleapis.com/token": R(200, {"access_token": "a"}),
    })  # fmt: skip


def test_everything_healthy_gives_no_findings_and_only_reads():
    http = healthy()
    got = run(http)
    assert set(got) == {"Telerivet SMS phone", "Twilio WhatsApp", "Vapi", "Gmail"}
    assert all(v == [] for v in got.values())
    assert {m for m, _ in http.calls} <= {"GET", "POST"} and not any("messages" in u for _, u in http.calls)


def test_an_sms_phone_not_seen_for_hours_is_a_warning():
    http = healthy()
    http.routes["phones/PH1"] = R(
        200, {"last_active_time": int(NOW.timestamp()) - 5 * 3600, "send_paused": False}
    )
    (f,) = run(http)["Telerivet SMS phone"]
    assert f["severity"] == "urgent" and "offline" in f["title"].lower()


def test_a_paused_sms_phone_is_reported():
    http = healthy()
    http.routes["phones/PH1"] = R(200, {"last_active_time": int(NOW.timestamp()), "send_paused": True})
    (f,) = run(http)["Telerivet SMS phone"]
    assert "paused" in f["title"].lower()


def test_a_rejected_key_is_urgent_for_each_provider():
    http = Http(
        {"telerivet": R(401), "twilio": R(401), "vapi": R(401), "oauth2": R(400, {"error": "invalid_grant"})}
    )
    got = run(http)
    assert all(v and v[0]["severity"] == "urgent" for v in got.values())
    assert "token" in got["Gmail"][0]["title"].lower()


def test_low_twilio_balance_is_a_warning():
    http = healthy()
    http.routes["Balance.json"] = R(200, {"balance": "3.10", "currency": "USD"})
    (f,) = run(http)["Twilio WhatsApp"]
    assert f["severity"] == "warning" and "balance" in f["title"].lower()


def test_a_missing_vapi_assistant_is_urgent():
    http = healthy()
    http.routes["api.vapi.ai/assistant/as1"] = R(404)
    (f,) = run(http)["Vapi"]
    assert f["severity"] == "urgent" and "assistant" in f["title"].lower()


def test_an_unconfigured_provider_is_skipped_while_outbound_is_locked_and_urgent_when_it_is_open():
    quiet = dict(telerivet_api_key="", gmail_refresh_token="", vapi_api_key="", twilio_account_sid="")
    assert run(healthy(), **quiet) == {}
    loud = run(healthy(), outbound_enabled=True, **quiet)
    assert loud and all(v and v[0]["severity"] == "urgent" for v in loud.values())


def test_a_network_error_is_not_swallowed_so_the_health_run_reports_the_probe_failed():
    import pytest

    http = healthy()
    http.routes["phones/PH1"] = httpx.ConnectError("boom")
    with pytest.raises(httpx.ConnectError):
        run(http)


# ---- OpenAI (the AI reply agent's key) ------------------------------------------------------------------------------
def test_openai_key_that_works_is_quiet():
    out = run(Http({"api.openai.com": R(200, {"data": []})}), openai_api_key="sk-x")
    assert out["OpenAI"] == []


def test_openai_key_refused_is_urgent():
    out = run(Http({"api.openai.com": R(401)}), openai_api_key="sk-x")
    (f,) = out["OpenAI"]
    assert f["key"] == "probe:openai_key" and f["severity"] == "urgent" and "OPENAI_API_KEY" in f["fix"]


def test_openai_out_of_credit_is_urgent():
    out = run(
        Http({"api.openai.com": R(429, {"error": {"code": "insufficient_quota"}})}), openai_api_key="sk-x"
    )
    (f,) = out["OpenAI"]
    assert f["key"] == "probe:openai_quota" and f["severity"] == "urgent"


def test_openai_check_makes_a_tiny_billed_call_so_an_empty_balance_shows():
    """Listing models is free and keeps working at zero credit; a one-word embedding is billed (a tiny fraction of a cent)."""
    http = Http({"api.openai.com": R(200, {"data": []})})
    run(http, openai_api_key="sk-x")
    (call,) = [c for c in http.calls if "openai" in c[1] and c[0] == "POST"]
    assert call == ("POST", "https://api.openai.com/v1/embeddings")


def test_openai_credit_balance_exhausted_is_urgent():
    """The error OpenAI actually returned on 14 Dec 2026."""
    body = {"error": {"message": "You have no credits remaining.", "type": "insufficient_quota", "param": None,
                      "code": "credit_balance_exhausted"}}  # fmt: skip
    out = run(Http({"api.openai.com": R(429, body)}), openai_api_key="sk-x")
    (f,) = out["OpenAI"]
    assert f["key"] == "probe:openai_quota" and f["severity"] == "urgent"
    assert "billing" in f["fix"].lower()


def test_openai_rate_limit_alone_is_not_a_problem():
    out = run(Http({"api.openai.com": R(429, {"error": {"type": "requests", "code": "rate_limit_exceeded"}})}),
              openai_api_key="sk-x")  # fmt: skip
    assert out["OpenAI"] == []


def test_openai_not_set_is_not_checked_while_locked():
    assert "OpenAI" not in run(Http({}))


def test_resolved_alerts_say_who_resolved_them(client, db):
    from app.models import EngineAlert

    db.add(EngineAlert(key="k1", severity="warning", category="health", title="t", status="resolved",
                       resolved_by="Joanna", resolved_at=NOW))  # fmt: skip
    db.commit()
    items = client.get("/v1/engine/alerts?status=resolved", headers={"X-API-Key": "test-key"}).json()["items"]
    assert items[0]["resolved_by"] == "Joanna"


def test_a_retired_reply_agent_model_is_urgent():
    """16 Dec 2026: OpenAI shut gpt-5-mini down on 11 Dec; every client reply failed with 404 until OPENAI_MODEL changed."""
    http = Http(
        {
            "embeddings": R(200, {"data": []}),
            "models/gpt-5-mini": R(404, {"error": {"code": "model_not_found"}}),
        }
    )
    out = run(http, openai_api_key="sk-x", openai_model="gpt-5-mini")
    (f,) = out["OpenAI"]
    assert f["key"] == "probe:openai_model" and f["severity"] == "urgent" and "OPENAI_MODEL" in f["fix"]


def test_the_default_reply_agent_model_is_a_current_one():
    assert Settings().openai_model != "gpt-5-mini"
