"""Liveness: per-job locks (no duplicate processing), job heartbeats, service heartbeats.

* A task holds `dv:job-lock:<job id>` while it works on a job. A second delivery of the same job
  (Redis redelivery, a recovery re-queue, a double click) finds the lock and does nothing.
  The lock expires on its own (JOB_LOCK_TTL_SECONDS) if the worker dies, and every heartbeat
  extends it.
* `beat(db, job)` records progress (job.heartbeat_at) after each file, so a large account that
  is still moving is never treated as stuck.
* Services (scheduler, worker) write `dv:hb:<name>`; the watchdog alerts when one goes quiet.

Redis down: locks are skipped (the job status checks still stop most duplicates) and
heartbeats are kept only in the database.
"""

import contextvars
import logging
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache

log = logging.getLogger(__name__)
_current: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar(
    "dv_job_lock", default=None)
_override = {"redis": None, "set": False}


@lru_cache
def _real_redis():
    import redis

    from app.config import get_settings
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2,
                                socket_connect_timeout=2, decode_responses=True)


def redis_client():
    if _override["set"]:
        return _override["redis"]
    return _real_redis()


def use_redis(client) -> None:
    """Tests: replace Redis (None = no Redis)."""
    _override["redis"], _override["set"] = client, True


def _ttl() -> int:
    from app.config import get_settings
    return int(get_settings().job_lock_ttl_seconds)


@contextmanager
def job_lock(job_id):
    """Yields True when this process may work on the job, False when another one holds it."""
    key, token = f"dv:job-lock:{job_id}", uuid.uuid4().hex
    r = redis_client()
    got = True
    if r is not None:
        try:
            got = bool(r.set(key, token, nx=True, ex=_ttl()))
        except Exception as exc:  # noqa: BLE001
            log.warning("Job lock unavailable (%s); continuing without it", exc)
            r = None
    if not got:
        yield False
        return
    reset = _current.set((key, token))
    try:
        yield True
    finally:
        _current.reset(reset)
        if r is not None:
            try:
                if r.get(key) == token:
                    r.delete(key)
            except Exception:  # noqa: BLE001
                pass


def is_locked(job_id) -> bool:
    r = redis_client()
    if r is None:
        return False
    try:
        return bool(r.get(f"dv:job-lock:{job_id}"))
    except Exception:  # noqa: BLE001
        return False


def beat(db, job, at: datetime | None = None) -> None:
    """Progress on a job: heartbeat in the database, lock extended."""
    job.heartbeat_at = at or datetime.now(UTC)
    held = _current.get()
    r = redis_client() if held else None
    if r is not None:
        try:
            if r.get(held[0]) == held[1]:
                r.expire(held[0], _ttl())
        except Exception:  # noqa: BLE001
            pass


def service_beat(name: str, info: str = "") -> None:
    r = redis_client()
    if r is None:
        return
    try:
        r.set(f"dv:hb:{name}", f"{datetime.now(UTC).isoformat()}|{info}", ex=7 * 86400)
    except Exception:  # noqa: BLE001
        pass


def service_last_beat(name: str) -> tuple[datetime | None, str]:
    r = redis_client()
    if r is None:
        return None, ""
    try:
        raw = r.get(f"dv:hb:{name}")
    except Exception:  # noqa: BLE001
        return None, ""
    if not raw:
        return None, ""
    at, _, info = str(raw).partition("|")
    try:
        return datetime.fromisoformat(at), info
    except ValueError:
        return None, info


def queue_length(name: str = "verification") -> int | None:
    r = redis_client()
    if r is None:
        return None
    try:
        return int(r.llen(name))
    except Exception:  # noqa: BLE001
        return None
