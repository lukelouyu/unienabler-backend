"""Extra limits for sign-in, on top of core.middleware.RateLimitMiddleware.

login and refresh: 10 a minute per IP. register: 5 a minute per IP.
5 wrong passwords for one email from one IP locks that pair for 15 minutes.
Counts are in Django's cache, like the main rate limit.
"""
import time

from django.conf import settings
from django.core.cache import cache

from core.middleware import client_ip

LOCK_AFTER_FAILURES = 5
LOCK_SECONDS = 15 * 60


def over_limit(request, kind):
    """True when this IP has used up its per-minute allowance for this auth action."""
    limit = settings.AUTH_RATE_LIMITS.get(kind, 0)
    if not limit:
        return False
    key = f"auth:{kind}:{client_ip(request)}:{int(time.time() // 60)}"
    cache.add(key, 0, timeout=70)
    return cache.incr(key) > limit


def _fail_key(request, email):
    return f"auth:fail:{email}:{client_ip(request)}"


def is_locked(request, email):
    return (cache.get(_fail_key(request, email)) or 0) >= LOCK_AFTER_FAILURES


def record_failure(request, email):
    key = _fail_key(request, email)
    cache.add(key, 0, timeout=LOCK_SECONDS)
    cache.incr(key)
    cache.touch(key, LOCK_SECONDS)


def clear_failures(request, email):
    cache.delete(_fail_key(request, email))
