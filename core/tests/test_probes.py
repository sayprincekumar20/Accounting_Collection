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
