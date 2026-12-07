"""Who pays: Bill to parent, Account Level and the conflicts that go to Contacts to Fix."""

from app.domain.payer import Account, resolve_payer


def acct(id, level=None, parent=None, bill=None, name=None):
    return Account(
        id=id,
        name=name or id.upper(),
        level=level,
        parent_id=parent,
        bill_to_parent=bill,
        owner=None,
        collection_schedule=(),
    )


def pay(account_id, *accounts):
    p = resolve_payer(account_id, {a.id: a for a in accounts})
    return p.payer_id, p.issue, p.chain


def test_a_standalone_account_pays_for_itself():
    assert pay("a", acct("a", "Standalone")) == ("a", None, ("a",))


def test_bill_to_parent_on_sends_the_invoice_to_the_parent():
    assert pay("b", acct("b", "Branch", "p", True), acct("p", "Parent")) == ("p", None, ("b", "p"))


def test_bill_to_parent_off_means_it_pays_itself_even_with_a_parent():
    assert pay("b", acct("b", "Branch", "p", False), acct("p", "Parent")) == ("b", None, ("b",))
    assert pay("b", acct("b", "Branch", "p", None), acct("p", "Parent")) == ("b", None, ("b",))


def test_a_sub_parent_chain_goes_up_until_one_pays_for_itself():
    chain = (acct("b", "Branch", "s", True), acct("s", "Sub-Parent", "p", True), acct("p", "Parent"))
    assert pay("b", *chain) == ("p", None, ("b", "s", "p"))
    stops = (acct("b", "Branch", "s", True), acct("s", "Sub-Parent", "p", False), acct("p", "Parent"))
    assert pay("b", *stops) == ("s", None, ("b", "s"))


def test_each_conflict_is_reported_not_guessed():
    assert pay("zz", acct("a"))[:2] == (None, "NOT_LINKED")
    assert pay("a", acct("a", "Standalone", "p"), acct("p", "Parent"))[:2] == (None, "STANDALONE_HAS_PARENT")
    assert pay("a", acct("a", "Branch"))[:2] == (None, "NO_PARENT")
    assert pay("a", acct("a", "Sub-Parent"))[:2] == (None, "NO_PARENT")
    assert pay("a", acct("a", "Branch", "gone", True))[:2] == (None, "PARENT_NOT_SYNCED")
    assert pay("a", acct("a", "Branch", "p", True), acct("p", "Standalone"))[:2] == (
        None,
        "PARENT_LEVEL_INVALID",
    )
    assert pay("a", acct("a", "Branch", "p", True), acct("p", "Branch", "x", False), acct("x", "Parent"))[
        :2
    ] == (None, "PARENT_LEVEL_INVALID")


def test_a_blank_or_none_level_never_conflicts():
    assert pay("a", acct("a", None, "p", True), acct("p", "-None-")) == ("p", None, ("a", "p"))
    assert pay("a", acct("a", "-None-")) == ("a", None, ("a",))


def test_a_loop_ends_as_a_loop_issue():
    out = pay("a", acct("a", "Sub-Parent", "b", True), acct("b", "Sub-Parent", "a", True))
    assert out[:2] == (None, "LOOP")


def test_bill_to_parent_on_without_a_parent_means_it_pays_for_itself():
    """Bill to parent only applies when a parent exists (Prince, 7 Dec): a stand-alone shop with the tick is not a conflict."""
    assert pay("a", acct("a", "Standalone", None, True)) == ("a", None, ("a",))
    assert pay("a", acct("a", None, None, True)) == ("a", None, ("a",))
    assert pay("a", acct("a", "Parent", None, True)) == ("a", None, ("a",))


def test_a_branch_with_the_tick_but_no_parent_is_still_a_conflict():
    assert pay("a", acct("a", "Branch", None, True))[:2] == (None, "NO_PARENT")


def test_a_parent_that_is_the_account_itself_is_no_parent():
    """Zoho often fills Parent Account with the account itself (Prince, 7 Dec): that is no real parent."""
    assert pay("a", acct("a", "Standalone", "a")) == ("a", None, ("a",))
    assert pay("a", acct("a", "Standalone", "a", True)) == ("a", None, ("a",))
    assert pay("a", acct("a", "Parent", "a", True)) == ("a", None, ("a",))
    assert pay("a", acct("a", None, "a", True)) == ("a", None, ("a",))


def test_a_branch_whose_parent_is_itself_still_has_no_parent():
    assert pay("a", acct("a", "Branch", "a", True))[:2] == (None, "NO_PARENT")


def test_a_real_two_account_loop_is_still_reported():
    assert pay("a", acct("a", "Sub-Parent", "b", True), acct("b", "Sub-Parent", "a", True))[:2] == (
        None,
        "LOOP",
    )
