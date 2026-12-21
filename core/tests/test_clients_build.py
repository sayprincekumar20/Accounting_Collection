from app.domain.clients_build import build_branch, group_clients, is_internal, normalize_phone

TODAY = "2026-12-03"


def entry(cid, name, parent, email="", phone=""):
    return {"customer_id": cid, "customer_name": name, "parent_name": parent, "email": email, "phone": phone,
            "contact_person": "Ana", "credit_terms": "Net 30", "credit_limit": None, "segment": "", "ar_owner": ""}  # fmt: skip


def inv(n, bal, due, date="2026-11-01", total=1000, raw=None):
    return {"invoice_number": n, "balance": bal, "total": total, "due_date": due, "invoice_date": date,
            "salesperson_name": "Sam", "raw": raw or {}}  # fmt: skip


def test_branches_with_the_same_parent_and_contact_are_one_client():
    a = build_branch(entry("1", "Resto A", "Resto Group", "ap@x.ph"), [inv("I1", 500, "2026-11-15")], TODAY)
    b = build_branch(entry("2", "Resto B", "Resto Group", "ap@x.ph"), [inv("I2", 300, "2026-12-20")], TODAY)
    c = build_branch(
        entry("3", "Resto C", "Resto Group", "other@x.ph"), [inv("I3", 100, "2026-11-01")], TODAY
    )
    out = {g["client_id"]: g for g in group_clients([a, b, c])}
    g = out["RESTO GROUP___ap@x.ph"]
    assert (
        g["branch_count"] == 2
        and g["collection_amount"] == 800
        and g["overdue_total"] == 500
        and g["current_total"] == 300
    )
    assert (
        g["branch_customer_ids"] == ["1", "2"]
        and g["preferred_channel"] == "EMAIL"
        and g["due_date"] == "2026-11-15"
    )
    assert "RESTO GROUP___other@x.ph" in out


def test_phone_only_is_sms_and_no_contact_is_kept_but_never_contacted():
    p = build_branch(entry("1", "Shop", "Shop", "", "0917 123 4567"), [inv("I1", 500, "2026-11-15")], TODAY)
    n = build_branch(entry("2", "Lone", "Lone", "", ""), [inv("I2", 200, "2026-11-15")], TODAY)
    out = {g["client_id"]: g for g in group_clients([p, n])}
    assert out["SHOP___639171234567"]["preferred_channel"] == "SMS"
    nc = out["LONE___NOCONTACT"]
    assert (
        nc["preferred_channel"] == "NONE"
        and nc["email"] == ""
        and nc["phone"] == ""
        and nc["collection_amount"] == 200
    )


def test_counter_date_moves_the_due_date_and_the_status():
    raw = {"custom_fields": [{"customfield_id": "4489499000108697487", "value": "2026-12-01"}]}
    # invoice 2026-11-01 due 2026-11-15 = 14 days of terms; countered on 2026-12-01 -> due 2026-12-15: not overdue yet
    b = build_branch(entry("1", "R", "R", "a@x.ph"), [inv("I1", 500, "2026-11-15", raw=raw)], TODAY)
    assert b["details"][0]["status"] == "CURRENT" and b["details"][0]["rule_due_date"] == "2026-12-15"


def test_phone_normalisation_and_internal_accounts_follow_n8n():
    assert (
        normalize_phone("0917 123 4567") == "639171234567" and normalize_phone("9171234567") == "639171234567"
    )
    assert normalize_phone("12345") is None
    assert is_internal("MSSI", "x", "") and is_internal("A", "Rare Global Food Trading", "")
    assert is_internal("A", "B", "x@rareglobalfood.com") and not is_internal("Resto", "Resto A", "a@x.ph")


def test_employee_owner_matching_ignores_case_and_spacing_and_empty_list():
    from app.domain.sales_team import is_employee_owner

    assert is_employee_owner("MARK  Yap", "mark yap") is True
    assert is_employee_owner("Carla", "mark yap, jan") is False
    assert is_employee_owner("", "mark yap") is False
    assert is_employee_owner("Mark Yap", "") is False


def test_a_no_contact_client_keeps_its_account_owner():
    e = entry("3", "Jorico", "Jorico", "", "")
    e["ar_owner"] = "MARK YAP"
    out = group_clients([build_branch(e, [inv("I3", 300, "2026-11-15")], TODAY)])
    assert out[0]["client_id"].endswith("___NOCONTACT") and out[0]["ar_owner"] == "MARK YAP"


def test_a_branch_billed_to_its_parent_is_listed_on_the_client_row():
    e1 = entry("1", "Resto A", "Resto Group", "ap@x.ph") | {"bill_to_parent": True}
    e2 = entry("2", "Resto B", "Resto Group", "ap@x.ph")
    a = build_branch(e1, [inv("I1", 500, "2026-11-15")], TODAY)
    b = build_branch(e2, [inv("I2", 300, "2026-11-15")], TODAY)
    (g,) = group_clients([a, b])
    assert g["bill_to_parent_ids"] == ["1"]


def test_bill_to_parent_needs_a_real_parent_account():
    from app.domain.contact_pick import directory_entry

    def acct(**over):
        return {"zoho_id": "A1", "name": "Resto A", "parent_account": "Resto Group", "parent_account_id": "P1",
                "bill_to_parent": True} | over  # fmt: skip

    def billed(account):
        return directory_entry("1", "Resto A", {}, [], None, account)["bill_to_parent"]

    assert billed(acct()) is True
    assert billed(acct(bill_to_parent=False)) is False
    assert billed(acct(bill_to_parent=None)) is False
    assert billed(acct(parent_account_id="A1")) is False  # Zoho fills Parent Account with the account itself
    assert billed(acct(parent_account_id=None)) is False
    assert billed(None) is False
