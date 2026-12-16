import time

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse

WRITES = {"POST", "PATCH", "PUT", "DELETE"}


def client_ip(request):
    """The caller's IP. On Render it's the first address in X-Forwarded-For."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


class RateLimitMiddleware:
    """Too many API requests from one IP in a minute → 429 with a plain message.

    Counts live in memory (Django's default cache), so each gunicorn worker counts on its own.
    That's fine for a prototype: it stops a runaway loop or a script, not a determined attacker.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        per_minute = settings.RATE_LIMIT_PER_MINUTE
        if per_minute and request.path.startswith("/api/") and request.method != "OPTIONS":
            window = int(time.time() // 60)
            ip = client_ip(request)
            limits = [("all", per_minute)]
            if request.method in WRITES:
                limits.append(("write", settings.RATE_LIMIT_WRITES_PER_MINUTE))
            for kind, limit in limits:
                key = f"rl:{kind}:{ip}:{window}"
                cache.add(key, 0, timeout=70)
                if cache.incr(key) > limit:
                    response = JsonResponse({"error": "Too many requests. Please wait a minute and try again."}, status=429)
                    response["Retry-After"] = str(60 - int(time.time()) % 60)
                    return response
        return self.get_response(request)


class NoStoreMiddleware:
    """API answers are never cached, so the app always sees the latest tasks."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/") and not request.path.startswith("/api/docs"):
            response["Cache-Control"] = "no-store"
        return response
