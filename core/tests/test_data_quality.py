from app.domain.data_quality import (
    contact_findings,
    duplicate_accounts,
    email_problem,
    phone_problem,
    similar_names,
    spelling_variants,
    split_parents,
)


def test_phone_problems():
    assert phone_problem("0917 123 4567") is None and phone_problem("+63 917 123 4567") is None
    assert phone_problem("") is None
    assert phone_problem("1234") == "too short" and phone_problem("091712345678901") == "too long"
    assert "landline" in phone_problem("02 8123 4567")
    assert phone_problem("0812345678") is not None


def test_email_problems():
    assert email_problem("a@x.ph") is None and email_problem("") is None
    assert email_problem("a@x.ph; b@x.ph") == "more than one email, or spaces"
    assert email_problem("not-an-email") == "not a valid email address"


def test_duplicates_spellings_and_typos():
    accts = [{"zoho_id": "1", "name": "RDO Foods Corp."}, {"zoho_id": "2", "name": "RDO FOODS CORPORATION"},
             {"zoho_id": "3", "name": "Other Inc"}]  # fmt: skip
    assert [g["name_key"] for g in duplicate_accounts(accts)] == ["rdo foods"]
    assert spelling_variants(["RDO Foods Corp.", "RDO Foods Corporation", "Other"])[0]["spellings"] == ["RDO Foods Corp.", "RDO Foods Corporation"]  # fmt: skip
    assert similar_names(["Jollibee Foods Holdings", "Jollibee Foods Holding", "Zebra Meats"])
    assert not similar_names(["Alpha Meats", "Beta Fish"])


def test_contact_findings_and_split_parents():
    cl = [
        {"client_id": "A___a@x.ph", "client_name": "A", "preferred_channel": "EMAIL", "email": "a@x.ph", "phone": "6391711"},
        {"client_id": "A___b@x.ph", "client_name": "A", "preferred_channel": "EMAIL", "email": "b@x.ph", "phone": "639171234567"},
        {"client_id": "B___a@x.ph", "client_name": "B", "preferred_channel": "EMAIL", "email": "a@x.ph", "phone": ""},
        {"client_id": "C___NOCONTACT", "client_name": "C", "preferred_channel": "NONE", "email": "", "phone": ""},
    ]  # fmt: skip
    f = contact_findings(cl)
    assert f["bad_phone"][0]["problem"] == "too short"
    assert f["shared_by_unrelated_parents"] == [{"contact": "a@x.ph", "parents": ["A", "B"]}]
    assert split_parents(cl) == [{"parent": "A", "contacts": ["a@x.ph", "b@x.ph"]}]


def test_data_quality_endpoint_runs(client, db):
    r = client.get("/v1/data-quality", headers={"X-API-Key": "test-key", "X-Acting-User": "t"})
    assert r.status_code == 200 and r.json()["counts"]["duplicate_crm_accounts"] == 0
