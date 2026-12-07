"""Shared (all processes) request-rate limit and concurrency cap, kept in Redis.

Used for Zoho WorkDrive, which answers F7008 "Request rate limit exceeded" when called too fast.
Without Redis (tests, a local run) both fall back to an in-process version. Never raises because
Redis is down: then it only paces within this process.
"""

import logging
import threading
import time
import uuid
from contextlib import contextmanager

log = logging.getLogger(__name__)


class RateLimiter:
    """At most `per_minute` acquisitions per minute across processes (1-second windows of
    ceil(per_minute/60), plus a 60-second window of per_minute)."""

    def __init__(self, name: str, per_minute: int, redis=None, sleep=time.sleep,
                 clock=time.time) -> None:
        self.name, self.per_minute = name, max(1, int(per_minute))
        self._redis, self._sleep, self._clock = redis, sleep, clock
        self._lock = threading.Lock()
        self._local: list[float] = []

    def _try(self) -> float:
        """0 when a call may go now, else seconds to wait."""
        now = self._clock()
        per_sec = max(1, -(-self.per_minute // 60))
        if self._redis is not None:
            try:
                sec, minute = int(now), int(now // 60)
                pipe = self._redis.pipeline()
                pipe.incr(f"dv:rate:{self.name}:s:{sec}")
                pipe.expire(f"dv:rate:{self.name}:s:{sec}", 3)
                pipe.incr(f"dv:rate:{self.name}:m:{minute}")
                pipe.expire(f"dv:rate:{self.name}:m:{minute}", 120)
                in_sec, _, in_min, _ = pipe.execute()
                if in_min > self.per_minute:
                    return (minute + 1) * 60 - now + 0.05
                if in_sec > per_sec:
                    return (sec + 1) - now + 0.01
                return 0.0
            except Exception as exc:  # noqa: BLE001 - Redis down: pace locally
                log.warning("Rate limiter: Redis unavailable (%s), pacing in-process", exc)
        with self._lock:
            self._local = [t for t in self._local if now - t < 60]
            if len(self._local) >= self.per_minute:
                return 60 - (now - self._local[0]) + 0.05
            recent = [t for t in self._local if now - t < 1]
            if len(recent) >= per_sec:
                return 1 - (now - recent[0]) + 0.01
            self._local.append(now)
            return 0.0

    def acquire(self, max_wait: float = 300) -> float:
        """Blocks until a call may go; returns the seconds waited."""
        waited = 0.0
        while waited < max_wait:
            wait = self._try()
            if wait <= 0:
                return waited
            self._sleep(wait)
            waited += wait
        return waited


# atomic: drop holders older than ttl, take a slot when fewer than `limit` are held
_ACQUIRE = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, tonumber(ARGV[2]) - tonumber(ARGV[3]))
if redis.call('ZCARD', KEYS[1]) < tonumber(ARGV[4]) then
  redis.call('ZADD', KEYS[1], ARGV[2], ARGV[1])
  redis.call('EXPIRE', KEYS[1], ARGV[3])
  return 1
end
return 0
"""


class Semaphore:
    """At most `limit` holders at once across processes. A holder that dies is dropped after
    `ttl` seconds."""

    def __init__(self, name: str, limit: int, redis=None, ttl: int = 600,
                 sleep=time.sleep, clock=time.time) -> None:
        self.key, self.limit, self.ttl = f"dv:sem:{name}", max(1, int(limit)), ttl
        self._redis, self._sleep, self._clock = redis, sleep, clock
        self._local = threading.BoundedSemaphore(self.limit)

    @contextmanager
    def hold(self, max_wait: float = 600):
        token = uuid.uuid4().hex
        if self._redis is None:
            got = self._local.acquire(timeout=max_wait)
            try:
                yield
            finally:
                if got:
                    self._local.release()
            return
        waited = 0.0
        try:
            while waited < max_wait:
                try:
                    got = self._redis.eval(_ACQUIRE, 1, self.key, token, self._clock(),
                                           self.ttl, self.limit)
                except Exception as exc:  # noqa: BLE001 - Redis down: no cross-process cap
                    log.warning("Semaphore: Redis unavailable (%s)", exc)
                    break
                if int(got or 0) == 1:
                    break
                self._sleep(0.5)
                waited += 0.5
            yield
        finally:
            if self._redis is not None:
                try:
                    self._redis.zrem(self.key, token)
                except Exception:  # noqa: BLE001
                    pass
