"""Minimal Zoho WorkDrive client: list / create folders and upload files.

Needs a refresh token with the scopes WorkDrive.files.ALL (and WorkDrive.team.READ). The CRM
refresh token usually lacks them: set ZOHO_WORKDRIVE_REFRESH_TOKEN (see docs/workdrive.md).
"""

import logging
import time

import httpx

from app.config import Settings
from app.zoho.auth import ZohoTokenProvider
from app.zoho.errors import ZohoAPIError, ZohoTransientError

log = logging.getLogger(__name__)
_RETRY = {429, 500, 502, 503, 504}
_JSONAPI = "application/vnd.api+json"


class WorkDriveClient:
    def __init__(self, settings: Settings, tokens: ZohoTokenProvider,
                 http: httpx.Client | None = None, sleep=time.sleep) -> None:
        self._s = settings
        self._tokens = tokens
        self._http = http or httpx.Client(timeout=settings.zoho_timeout_seconds)
        self._sleep = sleep
        self._base = settings.zoho_workdrive_url.rstrip("/")

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        refreshed = False
        last = ""
        for attempt in range(self._s.zoho_max_retries + 1):
            headers = {"Authorization": f"Zoho-oauthtoken {self._tokens.get_token(refreshed)}",
                       "Accept": _JSONAPI, **kw.pop("headers", {})}
            try:
                resp = self._http.request(method, f"{self._base}{path}", headers=headers, **kw)
            except httpx.TransportError as exc:
                last = f"network error: {exc}"
                self._sleep(min(2**attempt, 30))
                continue
            if resp.status_code == 401 and not refreshed:
                refreshed = True
                continue
            if resp.status_code in _RETRY:
                last = f"HTTP {resp.status_code}"
                self._sleep(min(2**attempt, 30))
                continue
            if resp.status_code >= 400:
                raise ZohoAPIError(resp.status_code, resp.text[:500])
            return resp
        raise ZohoTransientError(f"WorkDrive {method} {path} failed after retries ({last})")

    def list_children(self, folder_id: str) -> list[dict]:
        """[{id, name, is_folder}] for everything directly inside a folder."""
        out, offset = [], 0
        while True:
            body = self._request("GET", f"/files/{folder_id}/files",
                                 params={"page[limit]": 50, "page[offset]": offset}).json()
            rows = body.get("data") or []
            for r in rows:
                a = r.get("attributes") or {}
                out.append({"id": r["id"], "name": a.get("name") or a.get("display_attr_name"),
                            "is_folder": a.get("type") == "folder"})
            if len(rows) < 50:
                return out
            offset += 50

    def create_folder(self, parent_id: str, name: str) -> str:
        body = {"data": {"attributes": {"name": name, "parent_id": parent_id}, "type": "files"}}
        resp = self._request("POST", "/files", json=body, headers={"Content-Type": _JSONAPI})
        return resp.json()["data"]["id"]

    def rename(self, file_id: str, name: str) -> None:
        body = {"data": {"attributes": {"name": name}, "type": "files"}}
        self._request("PATCH", f"/files/{file_id}", json=body, headers={"Content-Type": _JSONAPI})

    def upload_file(self, parent_id: str, file_name: str, data: bytes) -> None:
        self._request("POST", "/upload",
                      data={"parent_id": parent_id, "filename": file_name,
                            "override-name-exist": "false"},
                      files={"content": (file_name, data)})
