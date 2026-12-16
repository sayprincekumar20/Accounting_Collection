"""Health probes for the providers. Each one only READS (a status page, a balance, a token check): nothing is sent or called.
A probe returns dashboard findings; a probe that cannot even run is reported by run_checks as 'could not be checked'.

A provider that is not configured is skipped while outbound is locked (nothing depends on it yet) and is urgent once the
lock is open (sending would fail)."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from app.config import Settings
from app.engine.health import Finding, Probe, _f

TELERIVET = "https://api.telerivet.com/v1"
VAPI = "https://api.vapi.ai"
PHONE_OFFLINE_HOURS = 2
TWILIO_LOW_BALANCE = 5.0
OUT_OF_CREDIT = {
    "insufficient_quota",
    "credit_balance_exhausted",
}  # OpenAI error type/code for an empty balance


def _rejected(name: str, key: str, why: str, fix: str) -> list[Finding]:
    return [_f(key, "urgent", f"{name}: {why}", f"{name} refused the request ({why}).", "", fix)]


def _telerivet(s: Settings, http: Any) -> Callable[[datetime], list[Finding]]:
    def probe(now: datetime) -> list[Finding]:
        r = http.get(f"{TELERIVET}/projects/{s.telerivet_project_id}/phones/{s.telerivet_sms_phone_id}",
                     auth=(s.telerivet_api_key, ""))  # fmt: skip
        if r.status_code in (401, 403, 404):
            return _rejected("Telerivet", "probe:telerivet_key", "key or phone not accepted",
                             "Check TELERIVET_API_KEY, TELERIVET_PROJECT_ID and TELERIVET_SMS_PHONE_ID.")  # fmt: skip
        r.raise_for_status()
        d = r.json()
        if d.get("send_paused"):
            return [_f("probe:sms_paused", "urgent", "SMS phone is paused", "Telerivet shows sending as paused.",
                       "", "Resume sending on the phone in Telerivet.")]  # fmt: skip
        seen = d.get("last_active_time")
        if seen and now.timestamp() - float(seen) > PHONE_OFFLINE_HOURS * 3600:
            hours = int((now.timestamp() - float(seen)) // 3600)
            return [_f("probe:sms_offline", "urgent", "SMS phone looks offline",
                       f"The SMS phone was last seen about {hours} hours ago.", "",
                       "Check the phone: power, internet and the Telerivet app.")]  # fmt: skip
        return []

    return probe


def _twilio(s: Settings, http: Any) -> Callable[[datetime], list[Finding]]:
    def probe(now: datetime) -> list[Finding]:
        r = http.get(f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Balance.json",
                     auth=(s.twilio_account_sid, s.whatsapp_auth_token))  # fmt: skip
        if r.status_code in (401, 403):
            return _rejected("Twilio", "probe:twilio_key", "credentials not accepted",
                             "Check TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN.")  # fmt: skip
        r.raise_for_status()
        bal = float(r.json().get("balance") or 0)
        if bal < TWILIO_LOW_BALANCE:
            return [_f("probe:twilio_balance", "warning", "Twilio balance is low",
                       f"The WhatsApp provider balance is {bal:.2f}.", "", "Top up the Twilio balance.")]  # fmt: skip
        return []

    return probe


def _vapi(s: Settings, http: Any) -> Callable[[datetime], list[Finding]]:
    def probe(now: datetime) -> list[Finding]:
        r = http.get(
            f"{VAPI}/assistant/{s.vapi_assistant_id}", headers={"Authorization": f"Bearer {s.vapi_api_key}"}
        )
        if r.status_code in (401, 403):
            return _rejected("Vapi", "probe:vapi_key", "key not accepted", "Check VAPI_API_KEY.")
        if r.status_code == 404:
            return [_f("probe:vapi_assistant", "urgent", "Vapi: assistant not found",
                       "Grace's assistant id is not known to Vapi.", "", "Check VAPI_ASSISTANT_ID.")]  # fmt: skip
        r.raise_for_status()
        return []

    return probe


def _gmail(s: Settings, http: Any) -> Callable[[datetime], list[Finding]]:
    def probe(now: datetime) -> list[Finding]:
        r = http.post("https://oauth2.googleapis.com/token", data={
            "client_id": s.gmail_client_id, "client_secret": s.gmail_client_secret,
            "refresh_token": s.gmail_refresh_token, "grant_type": "refresh_token"})  # fmt: skip
        if r.status_code in (400, 401):
            return [_f("probe:gmail_token", "urgent", "Gmail token no longer works",
                       "Google refused the refresh token: bounce detection and email replies are stopped.", "",
                       "Create a new Gmail token (python -m app.tools.gmail_token) and update GMAIL_REFRESH_TOKEN.")]  # fmt: skip
        r.raise_for_status()
        return []

    return probe


def _openai(s: Settings, http: Any) -> Callable[[datetime], list[Finding]]:
    """The AI reply agent's key and credit. Listing models is free and keeps working at zero credit, so this makes the
    smallest billed call there is (a one-word embedding, a tiny fraction of a cent, once a day)."""

    def probe(now: datetime) -> list[Finding]:
        r = http.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {s.openai_api_key}"},
            json={"model": "text-embedding-3-small", "input": "ok"},
        )
        if r.status_code in (401, 403):
            return _rejected("OpenAI", "probe:openai_key", "key not accepted",
                             "Create a new key in OpenAI and update OPENAI_API_KEY in Dokploy (rgf-core), then redeploy.")  # fmt: skip
        if r.status_code == 429:
            err = (r.json() or {}).get("error") or {}
            if {str(err.get("type") or ""), str(err.get("code") or "")} & OUT_OF_CREDIT:
                return [_f("probe:openai_quota", "urgent", "OpenAI: out of credit",
                           "The AI reply agent cannot answer clients until the OpenAI account has credit again.", "",
                           "Add credit or raise the limit in the OpenAI billing settings.")]  # fmt: skip
            return []  # busy for a moment: not a problem
        r.raise_for_status()
        # The model the reply agent uses must still exist (16 Dec 2026: gpt-5-mini was shut down on 11 Dec and every
        # client reply failed until OPENAI_MODEL changed). Reading one model's details is free.
        m = http.get(
            f"https://api.openai.com/v1/models/{s.openai_model}",
            headers={"Authorization": f"Bearer {s.openai_api_key}"},
        )
        if m.status_code == 404:
            return [_f("probe:openai_model", "urgent", f"OpenAI: the reply agent's model {s.openai_model} is retired",
                       "The AI Reply Agent cannot answer any client message with this model.", "",
                       "Set OPENAI_MODEL in Dokploy (rgf-core) to a current model (see platform.openai.com/docs/"
                       "deprecations), then redeploy.")]  # fmt: skip
        return []

    return probe


def build_probes(settings: Settings, http: Any = None) -> list[Probe]:
    client = http or httpx.Client(timeout=15)
    wanted: list[tuple[str, bool, Any]] = [
        ("Telerivet SMS phone",
         bool(settings.telerivet_api_key and settings.telerivet_project_id and settings.telerivet_sms_phone_id), _telerivet),
        ("Twilio WhatsApp", bool(settings.twilio_account_sid and settings.whatsapp_auth_token), _twilio),
        ("Vapi", bool(settings.vapi_api_key and settings.vapi_assistant_id), _vapi),
        ("Gmail", bool(settings.gmail_client_id and settings.gmail_client_secret and settings.gmail_refresh_token), _gmail),
        ("OpenAI", bool(settings.openai_api_key), _openai),
    ]  # fmt: skip
    probes: list[Probe] = []
    for name, configured, factory in wanted:
        if configured:
            probes.append((name, factory(settings, client)))
        elif settings.outbound_enabled:
            key = f"probe:{name.lower().replace(' ', '_')}_missing"
            probes.append((name, lambda now, n=name, k=key: [_f(k, "urgent", f"{n} is not configured",
                           f"{n} settings are missing but outbound is open.", "", "Fill the settings in Dokploy.")]))  # fmt: skip
    return probes
