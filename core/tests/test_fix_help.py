"""Every reason a client lands on Contacts to Fix has a plain label and a how-to-fix line."""

from app.domain.fix_help import FIX_HELP, help_for

EMITTED = [
    "NOT_LINKED", "STANDALONE_HAS_PARENT", "NO_PARENT", "PARENT_NOT_SYNCED", "LOOP", "PARENT_LEVEL_INVALID",
    "NO_CONTACT", "NO_MOBILE", "BOUNCED",
]  # fmt: skip


def test_every_code_the_engine_can_emit_has_help():
    for code in EMITTED:
        label, how = help_for(code)
        assert label and how and label != code


def test_the_loop_help_says_to_break_the_loop_in_zoho():
    label, how = help_for("LOOP")
    assert "loop" in label.lower() and "Parent Account" in how


def test_an_unknown_code_still_returns_something_readable():
    assert help_for("SOMETHING_NEW") == ("SOMETHING_NEW", "Check this account in Zoho CRM.")
    assert "LOOP" in FIX_HELP
