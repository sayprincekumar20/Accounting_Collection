"""Grouping invoices by payer x mobile number, and what goes to Contacts to Fix."""

from app.domain.engine_groups import InvoiceIn, build_groups
from app.domain.payer import Account

TODAY = "2026-12-09"


def acct(id, name, level="Standalone", parent=None, bill=None, owner="CARLA", sched=()):
    return Account(id, name, level, parent, bill, owner, tuple(sched))


def inv(number, customer, account, balance=100.0, rule_due="2026-11-01", sales="CARLA"):
    return InvoiceIn(
        number, balance, rule_due, rule_due, customer, f"cust {customer}", account, sales, "co", "old"
    )


def contact(id, of=("Accounting",), mobile="09171234567", email="", modified="2026-01-01", primary=False):
    return {"id": id, "full_name": f"P{id}", "contact_of": list(of), "is_primary": primary, "modified_time": modified, "mobile": mobile, "phone": "", "email": email}  # fmt: skip


PARENT = acct("p", "Famous Group", "Parent")


def branches(n, bill=True):
    return [acct(f"b{i}", f"Branch {i}", "Branch", "p", bill) for i in range(n)]


def test_three_branches_billing_to_the_parent_are_one_group_with_the_parents_contact():
    accounts = {a.id: a for a in [PARENT, *branches(3)]}
    contacts = {"p": [contact("1", mobile="0917 111 2222")], "b0": [contact("9", mobile="09999999999")]}
    invoices = [inv(f"I{i}", f"c{i}", f"b{i}", 100 + i) for i in range(3)]
    out = build_groups(invoices, accounts, contacts, TODAY)
    assert len(out.groups) == 1 and out.fix == []
    g = out.groups[0]
    assert g.key == "FAMOUS GROUP___639171112222" and g.mobile == "639171112222" and g.branch_count == 3
    assert g.person == "P1" and sorted(i.number for i in g.invoices) == ["I0", "I1", "I2"]
    assert g.overdue_total(TODAY) == 303.0


def test_the_same_number_under_two_payers_stays_two_groups():
    accounts = {"a": acct("a", "Alpha"), "z": acct("z", "Zeta")}
    contacts = {"a": [contact("1")], "z": [contact("2")]}
    out = build_groups([inv("I1", "c1", "a"), inv("I2", "c2", "z")], accounts, contacts, TODAY)
    assert sorted(g.key for g in out.groups) == ["ALPHA___639171234567", "ZETA___639171234567"]


def test_a_branch_that_pays_for_itself_uses_its_own_contact():
    accounts = {a.id: a for a in [PARENT, *branches(1, bill=False)]}
    contacts = {"p": [contact("1", mobile="09170000001")], "b0": [contact("2", mobile="09170000002")]}
    out = build_groups([inv("I1", "c1", "b0")], accounts, contacts, TODAY)
    assert [g.key for g in out.groups] == ["BRANCH 0___639170000002"]


def test_email_only_is_grouped_by_email_and_also_listed_to_fix():
    accounts = {"a": acct("a", "Alpha")}
    out = build_groups(
        [inv("I1", "c1", "a")], accounts, {"a": [contact("1", mobile="", email="Ar@Alpha.PH")]}, TODAY
    )
    assert [g.key for g in out.groups] == ["ALPHA___ar@alpha.ph"] and out.groups[0].mobile == ""
    assert [(f.code, f.payer_name) for f in out.fix] == [("NO_MOBILE", "Alpha")]


def test_no_contact_is_not_grouped_and_goes_to_fix_with_its_invoices():
    accounts = {"a": acct("a", "Alpha")}
    for contacts in ({}, {"a": [contact("1", of=("Sales",))]}, {"a": [contact("1", mobile="", email="")]}):
        out = build_groups([inv("I1", "c1", "a")], accounts, contacts, TODAY)
        assert out.groups == [] and [f.code for f in out.fix] == ["NO_CONTACT"] and "I1" in out.fix[0].detail


def test_a_hierarchy_conflict_is_not_grouped_and_goes_to_fix():
    accounts = {"a": acct("a", "Alpha", "Branch")}  # a branch without a parent
    out = build_groups([inv("I1", "c1", "a")], accounts, {"a": [contact("1")]}, TODAY)
    assert out.groups == [] and [f.code for f in out.fix] == ["NO_PARENT"]
    out = build_groups([inv("I2", "c2", None)], accounts, {}, TODAY)
    assert [f.code for f in out.fix] == ["NOT_LINKED"]


def test_five_branches_are_counted_and_only_overdue_money_is_overdue():
    accounts = {a.id: a for a in [PARENT, *branches(5)]}
    invoices = [
        inv(f"I{i}", f"c{i}", f"b{i}", 10, rule_due="2026-12-20" if i == 0 else "2026-11-01")
        for i in range(5)
    ]
    g = build_groups(invoices, accounts, {"p": [contact("1")]}, TODAY).groups[0]
    assert g.branch_count == 5 and g.overdue_total(TODAY) == 40.0


def test_internal_accounts_and_jackson_lim_are_flagged_not_dropped():
    accounts = {"a": acct("a", "MSSI Trading"), "b": acct("b", "Beta")}
    contacts = {"a": [contact("1")], "b": [contact("2", mobile="09175550000")]}
    out = build_groups(
        [inv("I1", "c1", "a"), inv("I2", "c2", "b", sales="Jackson Lim")], accounts, contacts, TODAY
    )
    by = {g.payer_name: g for g in out.groups}
    assert by["MSSI Trading"].internal is True and by["Beta"].jackson is True and by["Beta"].internal is False


def test_a_loop_names_the_accounts_in_it_so_whoever_fixes_zoho_can_find_them():
    accounts = {
        "a": Account("a", "Alpha Co", "Sub-Parent", "b", True, "CARLA", ()),
        "b": Account("b", "Beta Co", "Sub-Parent", "a", True, "CARLA", ()),
    }
    out = build_groups([inv("I1", "c1", "a")], accounts, {}, TODAY)
    (f,) = out.fix
    assert f.code == "LOOP" and f.chain == "Alpha Co > Beta Co" and "I1" in f.detail


def test_a_conflict_without_a_chain_has_an_empty_chain():
    out = build_groups([inv("I1", "c1", "zz")], {}, {}, TODAY)
    assert out.fix[0].chain == ""
