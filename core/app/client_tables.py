"""The client rows the approval, statement, issue and log services read, built from the Zoho data stored here."""

import threading
from datetime import UTC, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from app.config import Settings


class ClientTables(Protocol):
    def get_rows(self, table: str, column: str, value: str) -> list[dict[str, Any]]: ...
    def insert(self, table: str, rows: list[dict[str, Any]]) -> None: ...
    def update(self, table: str, column: str, value: str, data: dict[str, Any]) -> None: ...


class LocalTables:
    """A client's row is built from the Zoho data stored here, exactly as the Clients page builds it. Other tables are
    empty and writes are dropped: the backend keeps its own copy of every approval, log and escalation."""

    def __init__(self, session: Any, settings: Settings) -> None:
        self._session, self._settings = session, settings
        self._rows: dict[str, dict[str, Any]] | None = None
        self._lock = threading.Lock()

    def _built(self) -> dict[str, dict[str, Any]]:
        with self._lock:  # built once per request, even when several lookups run in parallel
            if self._rows is None:
                from app.api.contacts import build_clients
                from app.domain.client_rows import to_dashboard_row

                now = datetime.now(ZoneInfo("Asia/Manila"))
                stamp = datetime.now(UTC).isoformat()
                built = build_clients(self._session, self._settings, now.date().isoformat())
                self._rows = {c["client_id"]: to_dashboard_row(c, {}, stamp) for c in built}
            return self._rows

    def get_rows(self, table: str, column: str, value: str) -> list[dict[str, Any]]:
        if table != "clients" or column != "client_id":
            return []
        row = self._built().get(value)
        return [row] if row else []

    def insert(self, table: str, rows: list[dict[str, Any]]) -> None:
        return None

    def update(self, table: str, column: str, value: str, data: dict[str, Any]) -> None:
        return None


def client_tables(settings: Settings, session: Any) -> ClientTables:
    return LocalTables(session, settings)
