"""Copies the statement PDFs into the company Google Drive folder. This writes only to OUR OWN Drive: it never reaches a
client, so it is not behind the outbound lock. Needs GDRIVE_REFRESH_TOKEN (consent with the drive.file permission),
GDRIVE_FOLDER_ID and the same GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET."""

import json
from typing import Any

import httpx

from app.config import Settings

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id"
FILE_URL = "https://www.googleapis.com/drive/v3/files"


def client_pair(s: Settings) -> tuple[str, str]:
    """The OAuth client used for Drive: its own when set, otherwise the Gmail one."""
    return (s.gdrive_client_id or s.gmail_client_id, s.gdrive_client_secret or s.gmail_client_secret)


def configured(s: Settings) -> bool:
    cid, secret = client_pair(s)
    return bool(cid and secret and s.gdrive_refresh_token and s.gdrive_folder_id)


def _access_token(s: Settings, client: Any) -> str:
    cid, secret = client_pair(s)
    r = client.post(
        TOKEN_URL,
        data={"client_id": cid, "client_secret": secret,
              "refresh_token": s.gdrive_refresh_token, "grant_type": "refresh_token"},
    )  # fmt: skip
    r.raise_for_status()
    return str(r.json()["access_token"])


def upload(s: Settings, name: str, content: bytes, *, mime: str = "application/pdf", http: Any = None) -> str:
    """Puts one file in the folder and returns its Drive file id. (Not behind the outbound lock: it writes only to our
    own Drive and reaches no client.)"""
    if not configured(s):
        raise RuntimeError("Google Drive is not set up (GDRIVE_REFRESH_TOKEN / GDRIVE_FOLDER_ID)")
    return _put(s, name, content, mime, http or httpx.Client(timeout=60))


def _put(s: Settings, name: str, content: bytes, mime: str, client: Any) -> str:
    meta = json.dumps({"name": name, "parents": [s.gdrive_folder_id]}).encode()
    boundary = "rgfstatementboundary"
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
        + meta
        + f"\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n".encode()
        + content
        + f"\r\n--{boundary}--".encode()
    )
    r = client.post(
        UPLOAD_URL, content=body,
        headers={"Authorization": f"Bearer {_access_token(s, client)}",
                 "Content-Type": f"multipart/related; boundary={boundary}"},
    )  # fmt: skip
    r.raise_for_status()
    return str(r.json()["id"])


def delete(s: Settings, file_id: str, *, http: Any = None) -> None:
    """Removes a file this app made (used only by the set-up check)."""
    _remove(s, file_id, http or httpx.Client(timeout=30))


def _remove(s: Settings, file_id: str, client: Any) -> None:
    r = client.delete(
        f"{FILE_URL}/{file_id}", headers={"Authorization": f"Bearer {_access_token(s, client)}"}
    )
    r.raise_for_status()
