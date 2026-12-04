"""Turns a one-time Zoho Self Client code into a refresh token, using the client id and secret the backend already
has. Does NOT change anything in Zoho or in the backend; it prints the refresh token once. Run:
    python -m app.tools.zoho_token 1000.xxxxxxxx.yyyyyyyy
Then put the printed value in ZOHO_REFRESH_TOKEN (Dokploy, rgf-core-staging) and redeploy. The code works once and
only for a few minutes after it is generated.
"""

import json
import sys

import httpx

from app.config import get_settings


def exchange(code: str) -> dict[str, object]:
    st = get_settings()
    res = httpx.post(
        f"{st.zoho_accounts_url}/oauth/v2/token",
        data={
            "grant_type": "authorization_code", "code": code.strip(),
            "client_id": st.zoho_client_id, "client_secret": st.zoho_client_secret,
        },
        timeout=30,
    )  # fmt: skip
    return res.json()


def main(argv: list[str]) -> int:
    if not argv:
        print("Give the code:  python -m app.tools.zoho_token 1000.xxxx.yyyy")
        return 1
    out = exchange(argv[0])
    if "refresh_token" in out:
        print(json.dumps({"refresh_token": out["refresh_token"], "scope": out.get("scope")}, indent=1))
        print("Put refresh_token in ZOHO_REFRESH_TOKEN (Dokploy, rgf-core-staging) and redeploy.")
        return 0
    print(
        json.dumps(
            {
                "error": out.get("error", out),
                "hint": "Codes work once and expire after a few minutes: generate a new one",
            },
            indent=1,
        )
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
