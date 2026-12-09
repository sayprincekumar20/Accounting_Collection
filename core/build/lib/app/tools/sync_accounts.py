"""Reads the Zoho CRM account list through the read-only n8n feed and stores it in the backend.

    python -m app.tools.sync_accounts --dry-run --by NAME     (counts only, writes nothing)
    python -m app.tools.sync_accounts --by NAME               (needs wave2.zoho_sync on core)

Run it inside the api container (Dokploy terminal). It calls the backend's own endpoint, so the switch rules apply.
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
    res = httpx.post(f"{base}/v1/accounts/sync", json={"dry_run": args.dry_run}, headers=headers, timeout=180)
    print(res.status_code, res.text)
    return 0 if res.is_success else 1


if __name__ == "__main__":
    sys.exit(main())
