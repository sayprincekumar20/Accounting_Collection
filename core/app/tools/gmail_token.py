"""Gets (or checks) the Gmail refresh token used for bounce detection, reply intake and email sending.
Changes nothing in Gmail or in the backend; it only prints values for you to put in Dokploy. Three steps:

    python -m app.tools.gmail_token            -> prints a link; open it signed in as the collections mailbox, allow access.
                                                  The browser then lands on a page that fails to load (localhost):
                                                  copy the value after  code=  from the address bar.
    python -m app.tools.gmail_token 4/0Axxxx    -> trades that one-time code for the refresh token and prints it.
    python -m app.tools.gmail_token check       -> says whether the token saved in GMAIL_REFRESH_TOKEN still works.
    python -m app.tools.gmail_token drive       -> same first step, but for the Google Drive copy of the statements.
    python -m app.tools.gmail_token drive-code 4/0Axxxx -> trades that code for the token to put in GDRIVE_REFRESH_TOKEN.
                                                  (Uses GDRIVE_CLIENT_ID / _SECRET when set, else the Gmail client.)

Put the printed token in GMAIL_REFRESH_TOKEN (Dokploy, rgf-core-staging) and redeploy. Needs GMAIL_CLIENT_ID and
GMAIL_CLIENT_SECRET (an OAuth 'Desktop' or 'Web' client whose redirect includes http://localhost)."""

import json
import sys
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import Settings, get_settings

SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
)
DRIVE_SCOPES = ("https://www.googleapis.com/auth/drive.file",)
REDIRECT = "http://localhost"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def _pair(s: Settings, drive: bool) -> tuple[str, str]:
    if drive:
        return (s.gdrive_client_id or s.gmail_client_id, s.gdrive_client_secret or s.gmail_client_secret)
    return s.gmail_client_id, s.gmail_client_secret


def consent_url(s: Settings, scopes: tuple[str, ...] = SCOPES) -> str:
    q = {"client_id": _pair(s, scopes == DRIVE_SCOPES)[0], "redirect_uri": REDIRECT, "response_type": "code",
         "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent"}  # fmt: skip
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(q)


def exchange(s: Settings, code: str, http: Any = None, drive: bool = False) -> dict[str, Any]:
    cid, secret = _pair(s, drive)
    data = {"grant_type": "authorization_code", "code": code.strip(), "redirect_uri": REDIRECT,
            "client_id": cid, "client_secret": secret}  # fmt: skip
    r = http.post(TOKEN_URL, data=data) if http else httpx.post(TOKEN_URL, data=data, timeout=30)
    return r.json() if r.content else {}


def check(s: Settings, http: Any = None) -> tuple[bool, str]:
    data = {"grant_type": "refresh_token", "client_id": s.gmail_client_id,
            "client_secret": s.gmail_client_secret, "refresh_token": s.gmail_refresh_token}  # fmt: skip
    r = http.post(TOKEN_URL, data=data) if http else httpx.post(TOKEN_URL, data=data, timeout=30)
    body = r.json() if r.content else {}
    if r.status_code == 200 and "access_token" in body:
        return True, "ok"
    return False, str(body.get("error", r.status_code))[:80]


def main(argv: list[str]) -> int:
    s = get_settings()
    drive = bool(argv) and argv[0] in ("drive", "drive-code")
    if not all(_pair(s, drive)):
        print(
            "GDRIVE_CLIENT_ID and GDRIVE_CLIENT_SECRET (or the GMAIL_ ones) are not set."
            if drive
            else "GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET are not set."
        )
        return 1
    if not argv:
        print("Open this link signed in as the collections mailbox and allow access:\n")
        print(consent_url(s))
        print(
            "\nThe page that opens afterwards will not load. Copy the value after  code=  in the address bar, then run:"
        )
        print("    python -m app.tools.gmail_token <that value>")
        return 0
    if argv[0] == "drive":
        print(
            "Open this link signed in as the Google account that owns the statements folder and allow access:\n"
        )
        print(consent_url(s, DRIVE_SCOPES))
        print(
            "\nThen copy the value after  code=  from the address bar and run:  python -m app.tools.gmail_token drive-code <that value>"
        )
        return 0
    if argv[0] == "check":
        ok, why = check(s)
        print(
            "Gmail token works."
            if ok
            else f"Gmail token does NOT work: {why}. Make a new one (run without arguments)."
        )
        return 0 if ok else 1
    if argv[0] == "drive-code" and len(argv) < 2:
        print("Give the code: python -m app.tools.gmail_token drive-code <value after code=>")
        return 1
    out = exchange(s, argv[1], drive=True) if drive else exchange(s, argv[0])
    if "refresh_token" in out:
        print(json.dumps({"refresh_token": out["refresh_token"], "scope": out.get("scope")}, indent=1))
        where = "GDRIVE_REFRESH_TOKEN" if "drive" in str(out.get("scope", "")) else "GMAIL_REFRESH_TOKEN"
        print(f"Put refresh_token in {where} (Dokploy) and redeploy.")
        return 0
    print(json.dumps({"error": out.get("error", out),
                      "hint": "The code works once and expires in minutes: run without arguments for a new link"}, indent=1))  # fmt: skip
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
