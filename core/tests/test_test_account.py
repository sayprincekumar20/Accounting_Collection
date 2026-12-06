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
