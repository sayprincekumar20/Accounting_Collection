"""One shared Zoho client per process, with the access token cached in Redis."""

from functools import lru_cache

import redis

from app.config import get_settings
from app.zoho.auth import RedisTokenCache, ZohoTokenProvider, credentials_fingerprint
from app.zoho.client import ZohoClient


@lru_cache
def get_zoho_client() -> ZohoClient:
    s = get_settings()
    cache = RedisTokenCache(redis.Redis.from_url(s.redis_url), credentials_fingerprint(s))
    return ZohoClient(s, ZohoTokenProvider(s, cache))


@lru_cache
def get_workdrive_client():
    from app.zoho.workdrive import WorkDriveClient
    s = get_settings()
    token = s.zoho_workdrive_refresh_token
    s2 = s.model_copy(update={"zoho_refresh_token": token}) if token else s
    cache = RedisTokenCache(redis.Redis.from_url(s.redis_url),
                            "wd" + credentials_fingerprint(s2))
    from app.services.throttle import RateLimiter, Semaphore
    r = redis.Redis.from_url(s.redis_url, socket_timeout=2)
    return WorkDriveClient(s, ZohoTokenProvider(s2, cache),
                           limiter=RateLimiter("workdrive", s.workdrive_rate_per_minute, r),
                           uploads=Semaphore("workdrive-upload", s.workdrive_max_uploads, r))
