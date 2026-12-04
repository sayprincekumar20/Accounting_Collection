"""Shows what the live Zoho relay has received so far (read-only).

    python -m app.tools.zoho_status

Run it inside the api container (Dokploy terminal). The container has no curl, so this does the same job.
"""

import os
import sys

import httpx


def main() -> int:
    base = os.environ.get("CORE_LOCAL_URL", "http://127.0.0.1:8000")
    headers = {"X-API-Key": os.environ.get("SERVICE_API_KEY", ""), "X-Acting-User": "status"}
    res = httpx.get(f"{base}/v1/zoho/status", headers=headers, timeout=60)
    print(res.status_code, res.text)
    return 0 if res.is_success else 1


if __name__ == "__main__":
    sys.exit(main())
