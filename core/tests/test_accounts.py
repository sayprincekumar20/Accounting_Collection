import pytest
from fastapi.testclient import TestClient

from app.domain.accounts import match_account, name_key, passes

H = {"X-API-Key": "test-key", "X-Acting-User": "tester"}
ACC = [
    {"id": "1", "Account_Name": "Hann Philippines, Inc.", "Customer_Status": "Active", "Channel": "Key Accounts - Food Service",
     "Sub_Channel": None, "Account_Level": "Standalone"},
    {"id": "3", "Account_Name": "Pending Foods", "Customer_Status": "Pending Review"},
    {"id": "4", "Account_Name": "Blank Status Inc"},
    {"id": "2", "Account_Name": "Raspberry Kitchen Group", "Customer_Status": "Inactive", "Channel": "General Trade - Food Service",
     "Account_Level": "Parent"},
]  # fmt: skip


def test_name_key_ignores_case_punctuation_and_suffixes():
    assert name_key("Hann Philippines, Inc.") == name_key("HANN PHILIPPINES INC") == "hann"


def test_match_and_filters():
    by_key = {name_key(a["Account_Name"]): [{"channel": a.get("Channel"), "customer_status": a.get("Customer_Status"),
                                              "sub_channel": None, "account_level": a.get("Account_Level")}] for a in ACC}  # fmt: skip
    acct = match_account({"client_name": "HANN PHILIPPINES, INC."}, by_key)
    assert acct and passes(acct, {"status": ["Active"]}) and not passes(acct, {"status": ["Inactive"]})
    assert passes(None, {}) and not passes(None, {"channel": ["x"]})
    assert match_account({"client_name": "Nobody", "parent_name": "Nobody"}, by_key) is None


@pytest.fixture()
def client(db):
    from app.main import create_app

    return TestClient(create_app())


def _set_core(db):
    from app.models import FeatureSwitch

    db.get(FeatureSwitch, "wave2.zoho_sync").mode = "core"
    db.commit()


def test_import_needs_core_but_dry_run_is_free(client, db):
    assert client.post("/v1/accounts/import", json={"accounts": ACC}, headers=H).status_code == 409
    r = client.post("/v1/accounts/import", json={"accounts": ACC, "dry_run": True}, headers=H)
    assert r.json() == {"dry_run": True, "would_import": len(ACC)}


def test_import_options_and_filter(client, db):
    from app.models import N8nRow

    _set_core(db)
    assert client.post("/v1/accounts/import", json={"accounts": ACC, "complete": True}, headers=H).json()[
        "imported"
    ] == len(ACC)
    for cid, name in (("HANN___a", "Hann Philippines, Inc."), ("X___b", "Unknown Co")):
        db.add(
            N8nRow(
                table_name="clients",
                row_key=cid,
                data={"client_id": cid, "client_name": name, "parent_name": name},
            )
        )
    db.commit()
    opts = client.get("/v1/accounts/options", headers=H).json()
    assert opts["status"] == [
        {"value": "Active", "accounts": 1}, {"value": "Inactive", "accounts": 1},
        {"value": "Pending Review", "accounts": 1}, {"value": "Unset", "accounts": 1},
    ]  # fmt: skip
    r = client.get("/v1/accounts/filter", params={"status": "Active"}, headers=H).json()
    assert r["client_ids"] == ["HANN___a"] and r["unmatched"] == 1
    assert len(client.get("/v1/accounts/filter", headers=H).json()["client_ids"]) == 2
    db.add(
        N8nRow(table_name="clients", row_key="B", data={"client_id": "B", "client_name": "Blank Status Inc"})
    )
    db.commit()
    assert client.get("/v1/accounts/filter", params={"status": "Unset"}, headers=H).json()["client_ids"] == [
        "B"
    ]


def _zoho(monkeypatch, accounts=None, fail=False):
    """Zoho read directly with the backend's own keys (no n8n feed)."""
    import httpx

    from app.api import zoho as zoho_api
    from app.config import get_settings

    for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"):
        monkeypatch.setenv(k, "x")
    get_settings.cache_clear()

    class Fake:
        def accounts(self):
            if fail:
                raise httpx.ConnectError("down")
            return accounts

    monkeypatch.setattr(zoho_api, "zoho_factory", lambda s: Fake())


def test_sync_reads_zoho_and_never_drops_more_than_half(client, db, monkeypatch):
    from app.config import get_settings
    from app.models import CrmAccount

    try:
        _zoho(monkeypatch, ACC)
        r = client.post("/v1/accounts/sync", json={"dry_run": True}, headers=H).json()
        assert r["would_import"] == len(ACC) and db.query(CrmAccount).count() == 0
        assert client.post("/v1/accounts/sync", json={}, headers=H).status_code == 409  # switch not on core
        _set_core(db)
        assert client.post("/v1/accounts/sync", json={}, headers=H).json()["imported"] == len(ACC)
        _zoho(monkeypatch, ACC[:1])
        assert client.post("/v1/accounts/sync", json={}, headers=H).status_code == 409
        _zoho(monkeypatch, ACC, fail=True)
        assert client.post("/v1/accounts/sync", json={}, headers=H).status_code == 502
    finally:
        get_settings.cache_clear()


def test_sync_without_zoho_keys_is_a_clear_503(client, db):
    _set_core(db)
    r = client.post("/v1/accounts/sync", json={}, headers=H)
    assert r.status_code == 503 and "ZOHO_CLIENT_ID" in r.json()["detail"]


def test_match_uses_the_clients_sent_not_the_stored_copy(client, db):
    _set_core(db)
    client.post("/v1/accounts/import", json={"accounts": ACC, "complete": True}, headers=H)
    sent = [
        {"client_id": "A", "client_name": "HANN PHILIPPINES, INC.", "parent_name": "x"},
        {"client_id": "B", "client_name": "Nobody Co"},
    ]
    r = client.post("/v1/accounts/match", json={"clients": sent, "status": ["Active"]}, headers=H).json()
    assert r == {"client_ids": ["A"], "matched": 1, "unmatched": 1, "clients": 2}
    assert client.post("/v1/accounts/match", json={"clients": sent}, headers=H).json()["client_ids"] == [
        "A",
        "B",
    ]


def test_long_credit_terms_and_owner_text_are_saved(db):
    from app.api.accounts import AccountIn, _store
    from app.models import CrmAccount

    a = AccountIn(id="9", Account_Name="Long Co", Credit_Terms="Net 30 " * 40, Credit_Limit=123456789012345.5,
                  Industry="X" * 400, Owner={"name": "O" * 300, "id": "1"}, Parent_Account={"id": "7", "name": "P"})  # fmt: skip
    _store(db, [a], False, "t", "test")
    row = db.get(CrmAccount, "9")
    assert len(row.credit_terms) > 120 and len(row.owner_name) == 300 and row.parent_account_id == "7"
