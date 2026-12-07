"""Bill_to_parent (Zoho CRM Accounts checkbox): stored from every way accounts reach the backend, and a read-only check tool."""

from fastapi.testclient import TestClient

from app.models import CrmAccount, FeatureSwitch
from app.tools.check_zoho_fields import report
from app.zoho_client import ACCOUNT_FIELDS

H = {"X-API-Key": "test-key", "X-Acting-User": "tester"}


def test_the_field_is_requested_from_zoho():
    assert "Bill_to_parent" in ACCOUNT_FIELDS.split(",")


def _core(db, key="wave2.zoho_sync"):
    db.get(FeatureSwitch, key).mode = "core"
    db.commit()


def test_import_stores_true_false_and_unknown(db):
    from app.main import create_app

    _core(db)
    body = {
        "accounts": [
            {"id": "1", "Account_Name": "Branch A", "Bill_to_parent": True},
            {"id": "2", "Account_Name": "Branch B", "Bill_to_parent": False},
            {"id": "3", "Account_Name": "Old Account"},
        ]
    }
    assert TestClient(create_app()).post("/v1/accounts/import", json=body, headers=H).status_code == 200
    db.expire_all()
    assert [db.get(CrmAccount, i).bill_to_parent for i in ("1", "2", "3")] == [True, False, None]


def test_a_zoho_account_event_stores_it(db):
    from app.main import create_app

    _core(db)
    ev = {"account": {"id": "9", "Account_Name": "Eventful", "Bill_to_parent": True}}
    assert TestClient(create_app()).post("/v1/zoho/events", json=ev, headers=H).json()["applied"] is True
    db.expire_all()
    assert db.get(CrmAccount, "9").bill_to_parent is True


def test_the_check_reports_what_the_zoho_keys_can_see():
    ok = report({"Bill_to_parent", "Account_Level", "Parent_Account"})
    assert ok["bill_to_parent"] is True and ok["account_level"] is True and ok["missing"] == []
    bad = report({"Account_Level", "Parent_Account"})
    assert bad["bill_to_parent"] is False and bad["missing"] == ["Bill_to_parent"]


def test_field_check_falls_back_to_a_one_record_read_when_the_key_lacks_the_metadata_scope():
    import httpx

    from app.config import Settings
    from app.tools import check_zoho_fields as tool

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/oauth/v2/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if req.url.path.endswith("/settings/fields"):
            return httpx.Response(401, json={})
        fields = req.url.params["fields"]
        return httpx.Response(
            400 if "Bill_to_parent" in fields and "NOPE" in fields else 200, json={"data": []}
        )

    s = Settings(zoho_client_id="a", zoho_client_secret="b", zoho_refresh_token="c")
    from app.zoho_client import ZohoClient

    client = ZohoClient(s, httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.account_field_readable("Bill_to_parent") is True
    assert client.account_field_readable("Bill_to_parent,NOPE") is False
    assert tool.NEEDED[0] == "Bill_to_parent"
