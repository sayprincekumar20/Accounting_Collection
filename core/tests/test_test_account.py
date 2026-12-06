from app.domain.test_account import TEST_CLIENT_ID, with_test_account
from app.intake.gmail import client_by_email


def test_test_account_is_added_on_staging_only_and_only_once():
    real = [{"client_id": "ACME___a@x.ph", "client_name": "ACME"}]
    staged = with_test_account(real, "staging")
    assert [c["client_id"] for c in staged] == ["ACME___a@x.ph", TEST_CLIENT_ID]
    assert with_test_account(staged, "staging") == staged
    assert with_test_account(real, "production") == real


def test_an_email_from_the_test_address_now_finds_the_test_account():
    assert "pk8543264@gmail.com" in client_by_email(with_test_account([], "staging"))


def test_the_test_account_can_carry_a_phone_so_a_text_from_it_is_matched():
    from app.intake.channels import client_by_phone

    staged = with_test_account([], "staging", phone="639171234567")
    assert client_by_phone(staged, "09171234567")["client_id"] == TEST_CLIENT_ID
    assert client_by_phone(with_test_account([], "staging"), "09171234567") is None  # no phone configured


def test_production_never_gets_the_test_account_even_with_a_phone():
    assert with_test_account([], "production", phone="639171234567") == []


def test_the_webhook_runner_adds_it_through_the_staging_rule():
    import inspect

    from app.api import webhooks

    src = inspect.getsource(webhooks.get_inbound_runner)
    assert "with_test_account(clients, settings.app_env, settings.test_account_phone)" in src


def test_the_test_phone_is_a_setting_and_empty_by_default():
    from app.config import Settings

    assert Settings(_env_file=None).test_account_phone == ""
