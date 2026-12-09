from app.config import Settings
from app.tools.check_env import problems_for, report


def test_catches_the_label_prefix_quotes_and_spaces():
    assert problems_for("SMS_WEBHOOK_SECRETS", "secret = ABC")
    assert problems_for("SMS_WEBHOOK_SECRETS", '"ABC"')
    assert problems_for("SMS_WEBHOOK_SECRETS", "A, B")
    assert not problems_for("SMS_WEBHOOK_SECRETS", "ABC,DEF")


def test_format_rules_for_route_number_and_url():
    assert problems_for("SMS_VIBER_ROUTE_ID", "XX1") and not problems_for("SMS_VIBER_ROUTE_ID", "PN1")
    assert problems_for("SMS_OWN_NUMBER", "abc") and not problems_for("SMS_OWN_NUMBER", "09453450025")
    assert problems_for("PUBLIC_BASE_URL", "https://a.ph/") and not problems_for(
        "PUBLIC_BASE_URL", "https://a.ph"
    )


def test_report_never_prints_a_value():
    s = Settings(sms_webhook_secrets="TOPSECRETVALUE", openai_api_key="sk-abc123", _env_file=None)
    text, bad = report(s)
    joined = "\n".join(text)
    assert "TOPSECRETVALUE" not in joined and "sk-abc123" not in joined
    assert "MISSING  GMAIL_CLIENT_ID" in joined and "locked" in joined and bad is False
