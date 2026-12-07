"""Minimal Zoho WorkDrive client: list / create folders and upload files.

Needs a refresh token with the scopes WorkDrive.files.ALL (and WorkDrive.team.READ). The CRM
refresh token usually lacks them: set ZOHO_WORKDRIVE_REFRESH_TOKEN (see docs/workdrive.md).
"""

import logging
import random
import time
from contextlib import nullcontext

import httpx

from app.config import Settings
from app.zoho.auth import ZohoTokenProvider
from app.zoho.errors import ZohoAPIError, ZohoTransientError

log = logging.getLogger(__name__)
_RETRY = {429, 500, 502, 503, 504}
_JSONAPI = "application/vnd.api+json"
THROTTLED = "F7008"          # WorkDrive: "Request rate limit exceeded. Please retry again later."


def is_throttled(resp: httpx.Response) -> bool:
    if resp.status_code == 429:
        return True
    try:
        body = resp.json()
    except ValueError:
        return THROTTLED in resp.text[:2000]
    errors = body.get("errors") if isinstance(body, dict) else None
    return any(isinstance(e, dict) and e.get("id") == THROTTLED for e in errors or [])


class WorkDriveClient:
    """Every call: waits for the shared rate limit; uploads also take a slot of the shared
    concurrency cap. Throttling (F7008 / HTTP 429) and server errors are retried with
    exponential backoff + jitter. `stats` counts calls, retries and throttles for the job log."""

    def __init__(self, settings: Settings, tokens: ZohoTokenProvider,
                 http: httpx.Client | None = None, sleep=time.sleep, limiter=None,
                 uploads=None, rand=random.random) -> None:
        self._s = settings
        self._tokens = tokens
        self._http = http or httpx.Client(timeout=settings.zoho_timeout_seconds)
        self._sleep = sleep
        self._base = settings.zoho_workdrive_url.rstrip("/")
        self._limiter, self._uploads, self._rand = limiter, uploads, rand
        self.stats = {"calls": 0, "retries": 0, "throttled": 0, "waited_seconds": 0.0}

    def reset_stats(self) -> None:
        self.stats = {"calls": 0, "retries": 0, "throttled": 0, "waited_seconds": 0.0}

    def _backoff(self, attempt: int) -> float:
        base = float(getattr(self._s, "workdrive_backoff_base_seconds", 2.0))
        cap = float(getattr(self._s, "workdrive_backoff_max_seconds", 120.0))
        delay = min(cap, base * 2**attempt)
        return delay / 2 + self._rand() * delay / 2        # "equal jitter"

    def _wait(self, seconds: float) -> None:
        self.stats["waited_seconds"] = round(self.stats["waited_seconds"] + seconds, 2)
        self._sleep(seconds)

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        refreshed = False
        last = ""
        tries = int(getattr(self._s, "workdrive_max_retries", 6))
        extra_headers = kw.pop("headers", {})
        for attempt in range(tries + 1):
            if self._limiter is not None:
                waited = self._limiter.acquire()
                if waited:
                    self.stats["waited_seconds"] = round(self.stats["waited_seconds"] + waited, 2)
            headers = {"Authorization": f"Zoho-oauthtoken {self._tokens.get_token(refreshed)}",
                       "Accept": _JSONAPI, **extra_headers}
            self.stats["calls"] += 1
            try:
                resp = self._http.request(method, f"{self._base}{path}", headers=headers, **kw)
            except httpx.TransportError as exc:
                last = f"network error: {exc}"
                self.stats["retries"] += 1
                self._wait(self._backoff(attempt))
                continue
            if resp.status_code == 401 and not refreshed:
                refreshed = True
                continue
            if is_throttled(resp):
                last = "throttled (F7008)"
                self.stats["throttled"] += 1
                self.stats["retries"] += 1
                retry_after = resp.headers.get("Retry-After")
                delay = self._backoff(attempt)
                if retry_after and retry_after.isdigit():
                    delay = max(delay, float(retry_after))
                log.warning("WorkDrive throttled; retry %d in %.1fs", attempt + 1, delay,
                            extra={"event": "WORKDRIVE_THROTTLED"})
                self._wait(delay)
                continue
            if resp.status_code in _RETRY:
                last = f"HTTP {resp.status_code}"
                self.stats["retries"] += 1
                self._wait(self._backoff(attempt))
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
        with (self._uploads.hold() if self._uploads is not None else nullcontext()):
            self._upload(parent_id, file_name, data)

    def _upload(self, parent_id: str, file_name: str, data: bytes) -> None:
        self._request("POST", "/upload",
                      data={"parent_id": parent_id, "filename": file_name,
                            "override-name-exist": "false"},
                      files={"content": (file_name, data)})
