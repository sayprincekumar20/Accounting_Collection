"""The ZOHO FORM TEST ACCOUNT is fully paid, so it is not in the collectible clients. Staging tools use this bare record
(no invoices) so a test message can be answered end to end. Never used in production."""

from typing import Any

TEST_ACCOUNT = "zoho form test account"
TEST_CLIENT_ID = "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"


def bare_record(phone: str = "") -> dict[str, Any]:
    return {
        "client_id": TEST_CLIENT_ID, "client_name": "ZOHO FORM TEST ACCOUNT", "internal_account": False,
        "sales_team": True, "phone": phone, "collection_amount": 0, "branches": [{"branch_name": "ZOHO FORM TEST ACCOUNT", "details": []}],
    }  # fmt: skip


def with_test_account(clients: list[dict[str, Any]], app_env: str, phone: str = "") -> list[dict[str, Any]]:
    """The clients plus the test account when it is not already there. Production never gets it."""
    if app_env == "production" or any(TEST_ACCOUNT in str(c.get("client_name", "")).lower() for c in clients):
        return clients
    return [*clients, bare_record(phone)]
