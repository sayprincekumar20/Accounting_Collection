"""Read-only: can the backend's own Zoho keys see the CRM Accounts fields the reminder engine needs?

    python -m app.tools.check_zoho_fields
Prints which of Bill_to_parent, Account_Level and Parent_Account exist. Only a field-metadata GET is made."""

import json
import sys

from app.config import get_settings
from app.zoho_client import ZohoClient, ZohoError, direct_enabled

NEEDED = ("Bill_to_parent", "Account_Level", "Parent_Account")


def report(names: set[str]) -> dict[str, object]:
    return {
        "bill_to_parent": "Bill_to_parent" in names,
        "account_level": "Account_Level" in names,
        "missing": [n for n in NEEDED if n not in names],
    }


def main() -> int:
    settings = get_settings()
    if not direct_enabled(settings):
        print("The Zoho keys (ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_REFRESH_TOKEN) are not set here.")
        return 1
    client = ZohoClient(settings)
    try:
        names = client.account_field_names()
    except ZohoError as exc:
        if "401" not in str(exc):
            print(f"Zoho could not be read: {exc}")
            return 1
        # The key may lack the field-metadata scope: ask for each field on a single record instead.
        try:
            names = {n for n in NEEDED if client.account_field_readable(n)}
        except ZohoError as exc2:
            print(f"Zoho could not be read: {exc2}")
            return 1
    result = report(names)
    print(json.dumps(result, indent=2))
    return 0 if not result["missing"] else 2


if __name__ == "__main__":
    sys.exit(main())
