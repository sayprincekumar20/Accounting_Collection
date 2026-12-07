"""JSON logging with masking of sensitive values (TINs, ID numbers, OAuth tokens)."""

import json
import logging
import re
import sys
from datetime import UTC, datetime

# Philippine TIN: 9 digits + optional 3-5 digit branch code, with or without separators.
_TIN_RE = re.compile(r"\b\d{3}[- ]?\d{3}[- ]?\d{3}(?:[- ]?\d{3,5})?\b")
_TOKEN_RE = re.compile(r"(Zoho-oauthtoken\s+)\S+", re.IGNORECASE)
_SECRET_KV_RE = re.compile(
    r"((?:access_token|refresh_token|client_secret|api_key)[\"']?\s*[:=]\s*[\"']?)[^\"'\s,&}]+",
    re.IGNORECASE,
)


def mask_sensitive(text: str) -> str:
    text = _TOKEN_RE.sub(r"\1***", text)
    text = _SECRET_KV_RE.sub(r"\1***", text)
    return _TIN_RE.sub(lambda m: "***" + re.sub(r"\D", "", m.group(0))[-3:], text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": mask_sensitive(record.getMessage()),
        }
        for key in ("job_id", "account_id", "document_id", "batch_id", "event"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = mask_sensitive(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


_CONTEXT_KEYS = ("job_id", "account_id", "batch_id", "event")


class DatabaseLogHandler(logging.Handler):
    """Writes engine log lines (logger app.*, INFO and above) to the execution_logs table from a
    background thread, in small batches, so logging never slows a job down or breaks it.
    If the database is unreachable the lines are dropped (they are still in stdout)."""

    def __init__(self, component: str, flush_seconds: float = 2.0, max_queue: int = 10000):
        super().__init__(logging.INFO)
        import queue
        import threading
        self.component = component
        self._q: queue.Queue = queue.Queue(maxsize=max_queue)
        self._flush = flush_seconds
        self._thread = threading.Thread(target=self._run, name="db-log-writer", daemon=True)
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        if not record.name.startswith("app") or record.name == __name__:
            return
        try:
            details = None
            if record.exc_info:
                details = {"exception": mask_sensitive(
                    logging.Formatter().formatException(record.exc_info))[-8000:]}
            row = {
                "created_at": datetime.fromtimestamp(record.created, UTC),
                "level": record.levelname[:10], "component": self.component[:20],
                "logger": record.name[:120],
                "message": mask_sensitive(record.getMessage())[:4000],
                "details": details,
            }
            for key in _CONTEXT_KEYS:
                value = getattr(record, key, None)
                row[key] = str(value)[:60] if value is not None else None
            self._q.put_nowait(row)
        except Exception:  # noqa: BLE001 - full queue / bad record: drop the line
            pass

    def _run(self) -> None:
        import queue
        import time
        while True:
            rows = []
            try:
                rows.append(self._q.get(timeout=self._flush))
                while len(rows) < 500:
                    rows.append(self._q.get_nowait())
            except queue.Empty:
                pass
            if rows:
                self._write(rows)
            else:
                time.sleep(0.1)

    def _write(self, rows: list[dict]) -> None:
        try:
            from app.db.models import ExecutionLog
            from app.db.session import get_sessionmaker
            db = get_sessionmaker()()
            try:
                db.bulk_insert_mappings(ExecutionLog, rows)
                db.commit()
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001 - never let logging break the engine
            sys.stderr.write(f"execution log write failed: {exc}\n")

    def flush_now(self) -> None:
        """Tests / shutdown: write what is queued."""
        rows = []
        while not self._q.empty():
            rows.append(self._q.get_nowait())
        if rows:
            self._write(rows)


_db_handler: DatabaseLogHandler | None = None


def setup_logging(level: str = "INFO", component: str | None = None) -> None:
    """stdout JSON logging, plus the execution_logs table (LOG_TO_DATABASE) for the dashboard.
    `component`: api | worker | scheduler (default: env DV_COMPONENT, else api)."""
    import os
    global _db_handler
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    handlers: list[logging.Handler] = [handler]
    try:
        from app.config import get_settings
        s = get_settings()
        to_db = s.log_to_database and not s.database_url.startswith("sqlite")
    except Exception:  # noqa: BLE001
        to_db = False
    if to_db:
        name = component or os.environ.get("DV_COMPONENT") or "api"
        if _db_handler is None:
            _db_handler = DatabaseLogHandler(name)
        _db_handler.component = name
        handlers.append(_db_handler)
    root.handlers = handlers
    root.setLevel(level.upper())
    # httpx logs full URLs at INFO; keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
