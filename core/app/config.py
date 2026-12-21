"""Settings come from environment variables only (in Dokploy: the Environment tab). Nothing secret in code."""

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    database_url: str = "postgresql+psycopg://rgf:rgf@localhost:5432/rgf_core"
    # Shared secret sent by the dashboard server as X-API-Key. Empty means every protected endpoint refuses.
    service_api_key: str = ""
    # THE OUTBOUND LOCK. While False nothing in this backend may send a message or place a call (SMS, Viber,
    # WhatsApp, email, voice). Every module that can reach a client must call app.outbound.ensure_allowed() first.
    # It is switched on only by an explicit decision of the owner, per environment.
    outbound_enabled: bool = False
    # Zoho account owners who are Rare employees (comma separated). Their accounts are internal even though the owner
    # is in the Sales Team, so the Sales Team rule cannot catch them. Never texted or called; the statement PDF still works.
    employee_owners: str = "mark yap"
    # The reply agent (LangGraph). Same variable names as the dashboard. Drafts only while outbound_enabled is False.
    openai_api_key: str = ""
    openai_model: str = "gpt-6.1-terra"  # OpenAI's replacement for gpt-5-mini, shut down on 11 Dec 2026
    # Read-only Gmail intake of client replies (same variable names as the dashboard).
    gmail_business_email: str = ""
    ar_report_email: str = (
        ""  # where the weekly Contacts-to-Fix spreadsheet goes (held while outbound is locked)
    )
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    # Google Drive copy of every statement PDF (same OAuth client as Gmail, its own token and folder).
    # Optional: a separate OAuth client for Drive. When empty the Gmail client (GMAIL_CLIENT_ID / _SECRET) is used.
    gdrive_client_id: str = ""
    gdrive_client_secret: str = ""
    gdrive_refresh_token: str = ""
    gdrive_folder_id: str = ""
    gmail_send_refresh_token: str = ""  # only if the token above does not have the gmail.send permission
    # Inbound channel webhooks (no sending). Secrets are read from the service environment only.
    # SMS and Viber replies both arrive from the SMS gateway; its shared secrets (comma separated), the id of the
    # Viber route and our own gateway number (replies from it are ignored).
    sms_webhook_secrets: str = ""
    sms_viber_route_id: str = ""
    sms_own_number: str = ""
    # Viber replies from every client land in the shared Main Sales Telerivet project. Only contacts in the accounting
    # group are ours; this is checked with a read-only lookup (API key of the Telerivet organisation).
    telerivet_api_key: str = ""
    telerivet_project_id: str = ""  # the Accounting Automation project (its SMS phone sends the SMS replies)
    telerivet_sms_phone_id: str = ""
    telerivet_viber_project_id: str = "PJ0c188306515689f8"
    ar_viber_group_id: str = "CG6dfae74aed188170"
    # WhatsApp: the signing token of the WhatsApp provider and the public address of this backend (the signature covers it).
    # The same Twilio Auth Token the other services already hold; either name works.
    twilio_account_sid: str = ""
    twilio_whatsapp_number: str = ""
    # The approved WhatsApp template (Twilio Content SID, HX...) sent when the client has not written in the last 24
    # hours. Its media URL must end with {{6}} under <PUBLIC_BASE_URL>/v1/webhooks/media/wa/ (python -m app.tools.whatsapp_setup).
    whatsapp_template_sid: str = ""
    # Where the template's PDF link points: "backend" (the link above) or "drive" (TEMPORARY: the n8n-era template v3,
    # whose link is n8n's PDF Proxy fed with the statement's Google Drive copy ID). Back to "backend" once v4 is approved.
    whatsapp_template_media: str = "backend"
    whatsapp_auth_token: str = Field(
        "", validation_alias=AliasChoices("WHATSAPP_AUTH_TOKEN", "TWILIO_AUTH_TOKEN")
    )
    # Staging only: the phone of the ZOHO FORM TEST ACCOUNT, so a text from it is matched. Never used in production.
    test_account_phone: str = ""
    public_base_url: str = ""
    # Voice: the secret the voice provider sends with its webhooks.
    voice_webhook_secret: str = ""
    # Voice calls (Vapi). All three must be set before a call can ever be placed; the outbound lock still applies.
    vapi_api_key: str = ""
    vapi_assistant_id: str = ""
    vapi_phone_number_id: str = ""
    # Invoices whose open balance is below this % of the invoice total are not chased (withholding-tax leftovers).
    min_balance_pct: float = 1.1
    # The backend's own read-only Zoho API client (all three secrets must be set).
    zoho_client_id: str = ""
    zoho_client_secret: str = ""
    zoho_refresh_token: str = ""
    zoho_org_id: str = ""
    # Pause between Zoho Inventory calls that go customer by customer (its limit is about 100 calls a minute).
    zoho_call_gap_seconds: float = 0.7
    engine_daily_limit: int = 100  # messages or calls per channel per day, voice included
    zoho_calls_per_minute: int = 90  # Zoho allows 100: the rest is headroom for other users of the same key
    # Shared Zoho rate limiter (database `zoho_gate`, also used by rgf-purchases). Empty = the old in-process gate.
    zoho_gate_url: str = ""
    zoho_gate_service: str = "core"
    zoho_gate_minute_limit: int = 60  # this service's share of the organisation's calls per minute
    zoho_gate_day_limit: int = 0  # this service's own daily cap; 0 = counted only, no cap
    zoho_accounts_url: str = "https://accounts.zoho.com"
    zoho_inventory_url: str = "https://www.zohoapis.com"
    zoho_crm_url: str = "https://www.zohoapis.com"
    # Automatic reload of Zoho accounts and invoices. 0 = off. Needs wave2.zoho_sync on `core`.
    auto_refresh_hours: float = 0
    # Automatic Gmail intake (drafts only). 0 = off. Minutes between passes over the collections mailbox.
    auto_intake_minutes: float = 0
    # Reminder engine clock (jobs run in Manila time, one process at a time). Off until the owner turns it on.
    engine_scheduler_enabled: bool = False
    # Address the backend uses to call itself (the refresh calls its own sync endpoints).
    core_local_url: str = "http://127.0.0.1:8000"
    # Where confirmed statement PDFs are kept (a Docker volume on the server).
    statements_dir: str = "/data/statements"
    # RGF Sales Platform (salesplatform.rareglobalfood.com), connected by webhooks both ways. It sends held orders and
    # their changes to /v1/webhooks/sales, signed with SALES_WEBHOOK_SECRET; the AR team's decisions go back to
    # SALES_DECISION_URL, signed with SALES_DECISION_SECRET. Empty = that direction is off.
    sales_webhook_secret: str = ""
    sales_decision_secret: str = ""
    sales_decision_url: str = ""
    # The Sales Platform's status value for ON HOLD (AR), to confirm with the Sales team.
    sales_held_status: str = "held"


@lru_cache
def get_settings() -> Settings:
    return Settings()
