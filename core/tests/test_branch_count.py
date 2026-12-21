"""5+ branches (Prince, 21 Dec 2026): branches with "Bill to parent" ticked count together under their parent, whatever
contact they use; branches without it count only within their own contact (the client row)."""

from app.domain.approval_scope import multibranch_client_ids
from app.domain.groups import branch_counts, build_items


def row(cid, parent, branches, billed=()):
    return {
        "client_id": cid, "client_name": parent, "parent_name": parent, "status": "ACTIVE",
        "collection_amount": 10, "overdue_total": 10, "current_total": 0, "sales_team": True,
        "branch_customer_ids": ",".join(branches), "bill_to_parent_ids": ",".join(billed),
    }  # fmt: skip


def test_without_bill_to_parent_each_contact_counts_only_its_own_branches():
    rows = [row(f"P___c{i}@x.ph", "P", [f"b{i}"]) for i in range(6)]
    assert set(branch_counts(rows).values()) == {1}
    assert multibranch_client_ids(rows) == set()


def test_with_bill_to_parent_the_branches_count_under_the_parent_across_contacts():
    rows = [row(f"P___c{i}@x.ph", "P", [f"b{i}"], billed=[f"b{i}"]) for i in range(5)]
    assert set(branch_counts(rows).values()) == {5}
    assert multibranch_client_ids(rows) == {r["client_id"] for r in rows}


def test_one_contact_with_five_own_branches_is_5_plus_without_bill_to_parent():
    rows = [row("Q___a@x.ph", "Q", ["q1", "q2", "q3", "q4", "q5"]), row("Q___b@x.ph", "Q", ["q6"])]
    assert branch_counts(rows) == {"Q___a@x.ph": 5, "Q___b@x.ph": 1}
    assert multibranch_client_ids(rows) == {"Q___a@x.ph"}


def test_a_contact_mixing_billed_and_own_branches_counts_the_parents_billed_ones_plus_its_own():
    rows = [
        row("R___a@x.ph", "R", ["r1", "r2"], billed=["r1"]),  # r1 billed to parent, r2 paid by itself
        row("R___b@x.ph", "R", ["r3", "r4", "r5"], billed=["r3", "r4", "r5"]),
        row("R___c@x.ph", "R", ["r6", "r7"]),  # no bill to parent: only its own two
    ]
    assert branch_counts(rows) == {"R___a@x.ph": 5, "R___b@x.ph": 4, "R___c@x.ph": 2}


def test_rows_from_before_the_field_existed_count_per_contact():
    rows = [row(f"S___c{i}@x.ph", "S", [f"b{i}"]) for i in range(5)]
    for r in rows:
        del r["bill_to_parent_ids"]
    assert multibranch_client_ids(rows) == set()


def test_build_items_uses_the_same_count():
    rows = [row(f"P___c{i}@x.ph", "P", [f"b{i}"], billed=[f"b{i}"]) for i in range(5)] + [
        row(f"N___c{i}@x.ph", "N", [f"n{i}"]) for i in range(5)
    ]
    items = {i["client_id"]: i for i in build_items(rows, "2026-12-21")}
    assert items["P___c0@x.ph"]["multibranch"] is True and items["P___c0@x.ph"]["branch_count"] == 5
    assert items["N___c0@x.ph"]["multibranch"] is False and items["N___c0@x.ph"]["branch_count"] == 1
