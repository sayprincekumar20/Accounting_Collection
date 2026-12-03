"""Loads the CRM contacts and the Inventory link of each customer with an open invoice (read-only towards Zoho).

    python -m app.tools.sync_contacts --dry-run --by NAME
    python -m app.tools.sync_contacts --by NAME

Run it inside the api container. Customers are read one by one (about 400 per run); run it again until
"customers_to_read" is 0.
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
    args = ap.parse_args(argv)
    base = os.environ.get("CORE_LOCAL_URL", "http://127.0.0.1:8000")
    headers = {"X-API-Key": os.environ.get("SERVICE_API_KEY", ""), "X-Acting-User": quote(args.by)}
    res = httpx.post(
        f"{base}/v1/contacts/sync", json={"dry_run": args.dry_run}, headers=headers, timeout=1500
    )
    print(res.status_code, res.text)
    return 0 if res.is_success else 1


if __name__ == "__main__":
    sys.exit(main())
