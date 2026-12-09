"""Plain words for every reason a client is listed on Contacts to Fix: what is wrong and how to fix it in Zoho CRM."""

FIX_HELP: dict[str, tuple[str, str]] = {
    "NOT_LINKED": (
        "Invoice not linked to a CRM account",
        "Link the customer to its Account in Zoho CRM (the customer's Zoho Account field).",
    ),
    "STANDALONE_HAS_PARENT": (
        "Standalone account has a parent",
        "Either change Account Level to Branch, or clear the Parent Account: a Standalone account has no parent.",
    ),
    "NO_PARENT": (
        "Branch or Sub-Parent without a parent",
        "Choose the Parent Account in Zoho CRM, or change the Account Level to Standalone.",
    ),
    "PARENT_NOT_SYNCED": (
        "Parent account not found",
        "The Parent Account is missing from the last sync: check it exists and is not deleted in Zoho CRM.",
    ),
    "LOOP": (
        "Parent accounts form a loop",
        "The accounts listed point to each other as Parent Account. Open them in Zoho CRM and clear or correct "
        "the Parent Account on one of them so the chain ends at a Parent.",
    ),
    "PARENT_LEVEL_INVALID": (
        "Parent has the wrong account level",
        "A parent must have Account Level Parent or Sub-Parent. Correct the level, or choose another Parent Account.",
    ),
    "NO_CONTACT": (
        "No phone or email",
        "Add an Accounting contact with a mobile number and an email in Zoho CRM (Contact of = Accounting).",
    ),
    "NO_MOBILE": (
        "No mobile number",
        "Add the contact's mobile number (09XX XXX XXXX) in Zoho CRM so texts and calls can reach them.",
    ),
    "BOUNCED": (
        "Email bounced",
        "Ask the client or the sales person for the correct email, then update it in Zoho CRM.",
    ),
}


def help_for(code: str) -> tuple[str, str]:
    return FIX_HELP.get(code, (code, "Check this account in Zoho CRM."))
