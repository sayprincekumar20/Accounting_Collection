"""Which contact of the paying account: Accounting, else Account Primary Contact, mobile and email from that contact."""

import pytest

from app.domain.payer_contact import Picked, ph_mobile, pick_payer_contact


def c(id, of=None, primary=False, modified="2026-01-01", mobile="", phone="", email=""):
    return {"id": id, "full_name": f"P{id}", "contact_of": of or [], "is_primary": primary, "modified_time": modified,
            "mobile": mobile, "phone": phone, "email": email}  # fmt: skip


def test_accounting_beats_primary():
    got = pick_payer_contact(
        [c("1", primary=True, mobile="09171112222"), c("2", ["Accounting"], mobile="09173334444")]
    )
    assert got == Picked("P2", "Accounting", "639173334444", "", "OK")


def test_accounting_ties_prefer_the_marked_primary_then_the_newest():
    assert (
        pick_payer_contact(
            [
                c("1", ["Accounting"], modified="2026-05-01", mobile="09171110001"),
                c("2", ["Accounting"], True, mobile="09171110002"),
            ]
        ).person
        == "P2"
    )
    assert (
        pick_payer_contact(
            [
                c("1", ["Accounting"], modified="2026-01-01", mobile="09171110001"),
                c("2", ["Accounting"], modified="2026-06-01", mobile="09171110002"),
            ]
        ).person
        == "P2"
    )


def test_primary_is_used_when_there_is_no_accounting_contact():
    assert pick_payer_contact(
        [c("1"), c("2", primary=True, mobile="0917 111 2222", email="a@x.ph")]
    ) == Picked("P2", "Primary", "639171112222", "a@x.ph", "OK")


def test_no_accounting_and_no_primary_is_none():
    assert pick_payer_contact([c("1"), c("2", ["Sales"])]) is None
    assert pick_payer_contact([]) is None


@pytest.mark.parametrize("raw, want", [
    ("+63 917-123-4567", "639171234567"), ("0917 123 4567", "639171234567"), ("9171234567", "639171234567"),
    ("639171234567", "639171234567"), ("(02) 8123 4567", ""), ("8123456", ""), ("", ""), (None, ""),
])  # fmt: skip
def test_mobile_normalisation_accepts_philippine_mobiles_only(raw, want):
    assert ph_mobile(raw) == want


def test_a_landline_in_the_mobile_field_is_not_a_mobile_and_the_phone_field_is_not_used():
    got = pick_payer_contact(
        [c("1", ["Accounting"], mobile="(02) 8123 4567", phone="09171234567", email="a@x.ph")]
    )
    assert got.mobile == "" and got.email == "a@x.ph" and got.status == "NO_MOBILE"


def test_neither_mobile_nor_email_is_no_contact():
    assert pick_payer_contact([c("1", ["Accounting"])]).status == "NO_CONTACT"
