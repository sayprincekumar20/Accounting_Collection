from app.config import Settings
from app.tools.simulate_inbound import build_event, refusal


def test_the_event_looks_like_a_gateway_sms_and_uses_the_first_secret():
    s = Settings(_env_file=None, sms_webhook_secrets="one,two", test_account_phone="639171234567")
    e = build_event(s, "hello", "id1")
    assert e["event"] == "incoming_message" and e["secret"] == "one" and e["from_number"] == "+639171234567"
    assert e["content"] == "hello" and e["id"] == "id1" and e["phone_id"] != s.sms_viber_route_id


def test_it_refuses_in_production_and_without_the_test_phone_or_secret():
    ok = dict(_env_file=None, sms_webhook_secrets="one", test_account_phone="639171234567")
    assert refusal(Settings(**ok, app_env="staging")) == ""
    assert "production" in refusal(Settings(**ok, app_env="production"))
    assert "TEST_ACCOUNT_PHONE" in refusal(
        Settings(_env_file=None, sms_webhook_secrets="one", app_env="staging")
    )
    assert "SMS_WEBHOOK_SECRETS" in refusal(
        Settings(_env_file=None, test_account_phone="6391", app_env="staging")
    )
