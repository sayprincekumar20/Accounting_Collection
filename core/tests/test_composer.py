"""Composer: which channel, what the text says (from the frozen snapshot only), and the statement file name."""

from app.engine.composer import choose_channel, compose, statement_filename


def inv(number, balance, due, overdue, customer="Branch A"):
    return {
        "number": number,
        "balance": balance,
        "due_date": due,
        "overdue": overdue,
        "customer_name": customer,
    }


def snap(invoices, person="Pearl Santos", payer="Famous Group"):
    return {
        "payer": payer,
        "person": person,
        "invoices": invoices,
        "total": sum(i["balance"] for i in invoices),
    }


# --- channel (Prince, 12 Dec 2026): a client with a usable email gets the reminder by email (plus Grace's call); without
# one, an 11+ digit mobile with something overdue goes by Viber, any other mobile by SMS
def test_email_and_mobile_goes_by_email_first():
    assert choose_channel("639171112222", "a@b.ph", overdue_total=100) == "email"
    assert choose_channel("639171112222", "a@b.ph", overdue_total=0) == "email"


def test_a_mobile_only_with_something_overdue_goes_by_viber():
    assert choose_channel("639171112222", None, overdue_total=100) == "viber"
    assert choose_channel("639171112222", "  ", overdue_total=100) == "viber"


def test_a_mobile_only_with_nothing_overdue_goes_by_sms():
    assert choose_channel("639171112222", "", overdue_total=0) == "sms"


def test_a_short_number_is_not_a_viber_number_so_it_falls_to_sms():
    assert choose_channel("0917111", None, overdue_total=100) == "sms"


def test_email_only_goes_by_email_and_nothing_at_all_is_none():
    assert choose_channel(None, "a@b.ph", overdue_total=100) == "email"
    assert choose_channel(None, None, overdue_total=100) is None


def test_the_email_says_the_statement_is_attached():
    t = compose("email", snap([inv("1", 1, "2026-11-01", True)]))
    assert "Your statement of account is attached as a PDF." in t and "itemized" not in t and "http" not in t


# --- SMS: one part, at most 155 characters, counts overdue and current invoices
def test_sms_counts_overdue_and_current_invoices_and_stays_in_one_part():
    s = snap(
        [
            inv("1", 1000, "2026-11-01", True),
            inv("2", 500, "2026-11-02", True),
            inv("3", 250, "2026-12-30", False),
        ]
    )
    t = compose("sms", s)
    assert "2 overdue invoices and 1 current invoice" in t and "PHP 1,750.00" in t and len(t) <= 155


def test_sms_shortens_the_company_then_drops_thank_you_then_the_name_to_fit():
    s = snap(
        [inv(str(n), 1234567.89, "2026-11-01", True) for n in range(40)], person="Maximilian-Bartholomew"
    )
    t = compose("sms", s)
    assert len(t) <= 155 and t.startswith("Hi") and "Rare Global Food" in t


def test_sms_with_no_person_says_hi_without_a_name():
    t = compose("sms", snap([inv("1", 10, "2026-11-01", True)], person=""))
    assert t.startswith("Hi, you have 1 overdue invoice")


# --- Viber (and WhatsApp): short branch lines, PDF note, never a link
def test_viber_lists_each_branch_with_its_amount_and_says_the_pdf_is_attached():
    s = snap([inv("1", 1000, "2026-11-01", True, "Branch A"), inv("2", 500, "2026-11-02", True, "Branch B")])
    t = compose("viber", s)
    assert t.startswith("Hi Pearl Santos,")
    assert "Branch: Branch A — PHP 1,000.00" in t and "Branch: Branch B — PHP 500.00" in t
    assert "Total Outstanding : PHP 1,500.00" in t
    assert "attached as a PDF" in t and "http" not in t


# --- Email: full branch and invoice lines
def test_email_has_every_invoice_with_its_due_date():
    s = snap([inv("INV-1", 1000, "2026-11-01", True, "Branch A")])
    t = compose("email", s)
    assert "Branch Name : Branch A" in t and "INV INV-1 — PHP 1,000.00 (Due: Nov 1, 2026)" in t
    assert "Amount Due : PHP 1,000.00" in t and "Total Outstanding : PHP 1,000.00" in t
    assert t.rstrip().endswith("Rare Global Food Trading Corp.")


def test_the_greeting_uses_the_payer_when_there_is_no_contact_person():
    t = compose("email", snap([inv("1", 1, "2026-11-01", True)], person=""))
    assert t.startswith("Hi Famous Group,")


# --- statement file name: (BRANCH) PARENT - Statement - YYYY-MM-DD
def test_one_branch_under_a_parent_is_named_branch_in_brackets_then_the_parent():
    assert (
        statement_filename("FOUR C'S MEAT TRADING", ["MANILA WET MARKET"], "2026-11-25")
        == "(MANILA WET MARKET) FOUR C'S MEAT TRADING - Statement - 2026-11-25"
    )


def test_several_branches_use_the_paying_account_name_only():
    assert statement_filename("Famous Group", ["Branch A", "Branch B"], "2026-11-25") == (
        "Famous Group - Statement - 2026-11-25"
    )


def test_a_client_that_is_its_own_payer_has_no_brackets():
    assert (
        statement_filename("Lonely Co", ["Lonely Co"], "2026-11-25") == "Lonely Co - Statement - 2026-11-25"
    )


def test_characters_not_allowed_in_file_names_are_replaced_and_apostrophes_kept():
    name = statement_filename('A/B: "C" <D>', ["X|Y?"], "2026-11-25")
    assert not any(ch in name for ch in '/\\:*?"<>|') and statement_filename(
        "Four C's", ["Four C's"], "2026-11-25"
    ).startswith("Four C's")
