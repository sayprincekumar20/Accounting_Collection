"""Read-only lookup in the SMS/Viber gateway: is this contact in a given group? One GET per question, nothing is
changed and nothing is sent. Used to tell an accounting Viber conversation from a sales one."""

from typing import Any

import httpx

BASE = "https://api.telerivet.com/v1"


class TelerivetReader:
    def __init__(self, api_key: str, project_id: str, http: Any = None):
        self.project_id = project_id
        self.auth = (api_key, "")
        self.http = http or httpx.Client(timeout=15)

    def _groups(self, data: dict[str, Any]) -> list[str]:
        return [str(g) for g in (data.get("group_ids") or [])]

    def contact_group_ids(self, *, contact_id: str = "", phone: str = "") -> list[str]:
        if contact_id:
            r = self.http.get(f"{BASE}/projects/{self.project_id}/contacts/{contact_id}", auth=self.auth)
            r.raise_for_status()
            return self._groups(r.json())
        if not phone:
            return []
        r = self.http.get(
            f"{BASE}/projects/{self.project_id}/contacts",
            params={"phone_number": f"+{phone.lstrip('+')}", "page_size": 1}, auth=self.auth,
        )  # fmt: skip
        r.raise_for_status()
        rows = r.json().get("data") or []
        return self._groups(rows[0]) if rows else []

    def group_exists(self, group_id: str) -> bool:
        """Does this group id exist in the project? (A wrong AR_VIBER_GROUP_ID would silently drop every Viber reply.)"""
        r = self.http.get(f"{BASE}/projects/{self.project_id}/groups/{group_id}", auth=self.auth)
        if r.status_code == 404:
            return False
        r.raise_for_status()
        return True

    def in_group(self, group_id: str, *, contact_id: str = "", phone: str = "") -> bool:
        """False when the contact is unknown or the lookup fails: a missed draft is safer than a wrong one."""
        try:
            return group_id in self.contact_group_ids(contact_id=contact_id, phone=phone)
        except Exception:
            return False
