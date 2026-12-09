"""Shows which settings this deployment has, never their values. Run: python -m app.tools.check_env"""

import sys

from app.config import Settings, get_settings
from app.intake.channels import phone_key


def problems_for(name: str, value: str) -> list[str]:
    out = []
    if value != value.strip():
        out.append("has a space or line break at the start or end")
    if value[:1] in "\"'" or value[-1:] in "\"'":
        out.append("is wrapped in quotes (remove them)")
    low = value.lower().replace(" ", "")
    if low.startswith(("secret=", "key=", "token=")) or " = " in value:
        out.append("starts with a label such as 'secret =' (keep only the value)")
    if name == "SMS_WEBHOOK_SECRETS" and ", " in value:
        out.append("has a space after a comma (use SECRET1,SECRET2)")
    if name == "SMS_VIBER_ROUTE_ID" and not value.startswith("PN"):
        out.append("should start with PN")
    if name == "SMS_OWN_NUMBER" and not phone_key(value):
        out.append("is not a usable phone number")
    if name == "PUBLIC_BASE_URL" and (not value.startswith("https://") or value.endswith("/")):
        out.append("should start with https:// and have no trailing /")
    if name == "OPENAI_API_KEY" and not value.startswith("sk-"):
        out.append("should start with sk-")
    return out


def report(s: Settings) -> tuple[list[str], bool]:
    groups = [
        ("Core", [("SERVICE_API_KEY", s.service_api_key), ("ZOHO_CLIENT_ID", s.zoho_client_id),
                  ("ZOHO_CLIENT_SECRET", s.zoho_client_secret), ("ZOHO_REFRESH_TOKEN", s.zoho_refresh_token),
                  ("ZOHO_ORG_ID", s.zoho_org_id)]),
        ("Reply agent", [("OPENAI_API_KEY", s.openai_api_key), ("OPENAI_MODEL", s.openai_model)]),
        ("Gmail", [("GMAIL_BUSINESS_EMAIL", s.gmail_business_email), ("GMAIL_CLIENT_ID", s.gmail_client_id),
                   ("GMAIL_CLIENT_SECRET", s.gmail_client_secret), ("GMAIL_REFRESH_TOKEN", s.gmail_refresh_token)]),
        ("SMS and Viber", [("SMS_WEBHOOK_SECRETS", s.sms_webhook_secrets), ("SMS_VIBER_ROUTE_ID", s.sms_viber_route_id),
                           ("SMS_OWN_NUMBER", s.sms_own_number),
                           ("TELERIVET_API_KEY (Viber group check)", s.telerivet_api_key)]),
        ("WhatsApp", [("TWILIO_AUTH_TOKEN (or WHATSAPP_AUTH_TOKEN)", s.whatsapp_auth_token),
                      ("TWILIO_ACCOUNT_SID", s.twilio_account_sid), ("PUBLIC_BASE_URL", s.public_base_url)]),
        ("Voice", [("VOICE_WEBHOOK_SECRET", s.voice_webhook_secret)]),
        ("Sending (only used once you allow it)", [("TELERIVET_PROJECT_ID", s.telerivet_project_id),
                                                   ("TELERIVET_SMS_PHONE_ID", s.telerivet_sms_phone_id),
                                                   ("TWILIO_WHATSAPP_NUMBER", s.twilio_whatsapp_number)]),
    ]  # fmt: skip
    lines, bad = [], False
    for title, items in groups:
        lines.append(f"\n{title}")
        for name, value in items:
            short = name.split(" ")[0]
            if not value:
                lines.append(f"  MISSING  {name}")
                continue
            issues = problems_for(short, value)
            bad = bad or bool(issues)
            lines.append(
                f"  {'CHECK  ' if issues else 'ok     '}  {name} ({len(value)} characters)"
                + "".join(f"\n             -> {i}" for i in issues)
            )
    lines.append(
        f"\nAutomatic Gmail intake: {'every ' + str(s.auto_intake_minutes) + ' minutes' if s.auto_intake_minutes > 0 else 'off'}"
    )
    lines.append(f"Outbound sending: {'ON' if s.outbound_enabled else 'locked (off)'}")
    return lines, bad


def main() -> int:
    lines, bad = report(get_settings())
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
