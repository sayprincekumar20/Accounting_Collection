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


def test_parity_compares_clients_by_id_and_amount():
    from app.tools.client_parity import compare

    n8n = [{"client_id": "A___a@x", "collection_amount": 100}, {"client_id": "B___b@x", "collection_amount": 50},
           {"client_id": "C___c@x", "status": "INACTIVE", "collection_amount": 9}]  # fmt: skip
    backend = [
        {"client_id": "A___a@x", "collection_amount": 90},
        {"client_id": "D___d@x", "collection_amount": 5},
    ]
    r = compare(n8n, backend)
    assert (r["in_both"], r["only_in_n8n"], r["only_in_backend"], r["different_amount"]) == (1, 1, 1, 1)


def test_explain_separates_changed_contacts_from_new_and_no_contact():
    from app.tools.client_parity import explain

    n8n = [{"client_id": "A___old@x", "collection_amount": 1}, {"client_id": "Z___z@x", "collection_amount": 1},
           {"client_id": "R___r@x", "status": "INACTIVE"}]  # fmt: skip
    backend = [
        {"client_id": "A___new@x"},
        {"client_id": "N___NOCONTACT"},
        {"client_id": "R___r2@x"},
        {"client_id": "Q___q@x"},
    ]
    e = explain(n8n, backend)
    ob = e["only_in_backend"]
    assert ob["same parent exists in n8n with a DIFFERENT contact (contact changed or split)"]["count"] == 1
    assert ob["parent is retired in n8n"]["count"] == 1 and ob["parent not in n8n at all"]["count"] == 1
    assert sum(v["count"] for k, v in ob.items() if k.startswith("no contact")) == 1
    assert e["only_in_n8n"]["parent has nothing open in Zoho now (paid, or a test account)"]["count"] == 1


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
