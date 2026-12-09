"""Loads the members of the CRM Sales Team group (read-only towards Zoho). Run inside the api container:

    python -m app.tools.sync_sales_team --dry-run --by NAME
    python -m app.tools.sync_sales_team --by NAME

Needs the Zoho scopes ZohoCRM.settings.user_groups.READ and ZohoCRM.users.READ on the refresh token.
"""

import argparse
import os
import sys
from urllib.parse import quote

import httpx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--by", required=True, help="your name, recorded in the audit log")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--group", default="Sales Team")
    args = ap.parse_args(argv)
    base = os.environ.get("CORE_LOCAL_URL", "http://127.0.0.1:8000")
    headers = {"X-API-Key": os.environ.get("SERVICE_API_KEY", ""), "X-Acting-User": quote(args.by)}
    res = httpx.post(
        f"{base}/v1/sales-team/sync",
        json={"dry_run": args.dry_run, "group": args.group},
        headers=headers,
        timeout=900,
    )
    print(res.status_code, res.text)
    return 0 if res.is_success else 1


if __name__ == "__main__":
    sys.exit(main())
