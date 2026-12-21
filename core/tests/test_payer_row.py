"""Branches with "Bill to parent" ticked are one client row per paying parent, reached through the parent's own contact
(Contact of = Accounting, else Account Primary Contact), the way the reminder engine sends (Prince, 21 Dec 2026)."""

from app.domain.clients_build import build_branch, group_clients
from app.domain.payer import Account
from app.domain.payer_row import billed_to_parent

TODAY = "2026-12-21"


def acct(i, name, parent=None, bill=None, level=None):
    return Account(i, name, level, parent, bill, "Owner", ())


ACCOUNTS = {
    "P": acct("P", "Sodexo", level="Parent"),
    "B1": acct("B1", "Sodexo Makati", "P", True, "Branch"),
    "B2": acct("B2", "Sodexo Taguig", "P", True, "Branch"),
    "B3": acct("B3", "Sodexo Cebu", "P", False, "Branch"),  # pays for itself
    "S": acct("S", "Solo Resto", "S", True, "Standalone"),  # Zoho fills Parent Account with itself
}
CONTACTS = {
    "P": [
        {"full_name": "Primary Pat", "mobile": "09171112222", "email": "pat@sodexo.ph", "is_primary": True},
        {
            "full_name": "Acct Ana",
            "mobile": "0917 333 4444",
            "email": "ana@sodexo.ph",
            "contact_of": ["Accounting"],
        },
    ],
    "B1": [
        {
            "full_name": "Branch Ben",
            "mobile": "09175556666",
            "email": "ben@x.ph",
            "contact_of": ["Accounting"],
        }
    ],
}


def test_a_billed_branch_takes_the_parents_name_and_accounting_contact():
    out = billed_to_parent("B1", ACCOUNTS, CONTACTS)
    assert out == {
        "parent_name": "Sodexo", "contact_person": "Acct Ana", "phone": "639173334444", "email": "ana@sodexo.ph",
        "contact_source": "paying parent (Accounting)", "bill_to_parent": True,
    }  # fmt: skip


def test_without_an_accounting_contact_the_parents_primary_is_used():
    contacts = {"P": [c for c in CONTACTS["P"] if c.get("is_primary")]}
    out = billed_to_parent("B2", ACCOUNTS, contacts)
    assert (out["contact_person"], out["email"], out["contact_source"]) == (
        "Primary Pat", "pat@sodexo.ph", "paying parent (Primary)",
    )  # fmt: skip


def test_a_parent_without_contacts_gives_an_empty_contact_never_the_branchs():
    out = billed_to_parent("B1", ACCOUNTS, {"B1": CONTACTS["B1"]})
    assert (out["parent_name"], out["contact_person"], out["phone"], out["email"]) == ("Sodexo", "", "", "")


def test_branches_that_pay_for_themselves_or_have_no_real_parent_are_left_alone():
    assert billed_to_parent("B3", ACCOUNTS, CONTACTS) is None
    assert billed_to_parent("S", ACCOUNTS, CONTACTS) is None
    assert billed_to_parent("P", ACCOUNTS, CONTACTS) is None
    assert billed_to_parent("missing", ACCOUNTS, CONTACTS) is None


def test_billed_branches_with_different_own_contacts_become_one_row():
    def entry(cid, name, email):
        base = {"customer_id": cid, "customer_name": name, "parent_name": "Sodexo", "email": email, "phone": "",
                "contact_person": "x", "credit_terms": "Net 60", "credit_limit": None, "segment": "", "ar_owner": ""}  # fmt: skip
        return base | (billed_to_parent(cid, ACCOUNTS, CONTACTS) or {})

    inv = {"invoice_number": "I", "balance": 100, "total": 100, "due_date": "2026-12-01", "invoice_date": "2026-11-01",
           "salesperson_name": "", "raw": {}}  # fmt: skip
    rows = group_clients(
        [build_branch(entry(c, n, e), [inv | {"invoice_number": c}], TODAY)
         for c, n, e in (("B1", "Makati", "ben@x.ph"), ("B2", "Taguig", "other@y.ph"))]
    )  # fmt: skip
    assert [r["client_id"] for r in rows] == ["SODEXO___ana@sodexo.ph"]
    assert rows[0]["branch_customer_ids"] == ["B1", "B2"] and rows[0]["bill_to_parent_ids"] == ["B1", "B2"]
