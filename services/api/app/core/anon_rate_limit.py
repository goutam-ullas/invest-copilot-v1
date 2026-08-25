"""A rate limit for the endpoints pricing v2 opens to the public.

Eighteen lab and frontier endpoints serve anonymous callers. They are cheap —
deterministic arithmetic over pre-loaded series, no model calls — but cheap is
not the same as unlimited, and an open POST that runs a backtest is worth a
bound before it is worth an incident.

Deliberately narrow:

* Only the anonymous transition surface. Nothing else changes.
* Only callers with no `Authorization` header. A signed-in user is already
  accountable through their own quotas and plan; limiting them here would
  double-charge them for being logged in.
* Fails open. A limiter that 500s is worse than the load it was avoiding.

**This counts per process, not per cluster.** With more than one machine
serving traffic the effective ceiling is the limit times the machine count.
That is honest rather than ideal — a shared counter needs Redis, which this
does not have, and the purpose here is to stop a single client hammering the
endpoint rather than to enforce an exact global budget.
"""
from __future__ import annotations

import logging
import os
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

log = logging.getLogger(__name__)

# Paths opened to anonymous callers by pricing v2.
ANON_PREFIXES = ("/transition/lab", "/transition/frontier", "/transition/evidence")

WINDOW_SECONDS = int(os.getenv("ANON_RATE_WINDOW_SECONDS", "60"))
MAX_REQUESTS = int(os.getenv("ANON_RATE_MAX_REQUESTS", "60"))

# Bound the map so a spray of forged addresses cannot grow it without limit.
MAX_TRACKED_CLIENTS = int(os.getenv("ANON_RATE_MAX_CLIENTS", "20000"))

_hits: dict[str, deque] = defaultdict(deque)


def _client_key(request) -> str:
    # Fly puts the real address in Fly-Client-IP; X-Forwarded-For is the
    # general case. Both are client-supplied and therefore spoofable, which is
    # why this is a courtesy limit rather than a security control.
    for header in ("fly-client-ip", "x-forwarded-for"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    client = getattr(request, "client", None)
    return getattr(client, "host", None) or "unknown"


def _over_limit(key: str, now: float) -> bool:
    bucket = _hits[key]
    cutoff = now - WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= MAX_REQUESTS:
        return True
    bucket.append(now)
    return False


def _evict_if_needed() -> None:
    if len(_hits) <= MAX_TRACKED_CLIENTS:
        return
    now = time.monotonic()
    cutoff = now - WINDOW_SECONDS
    for key in [k for k, v in _hits.items() if not v or v[-1] < cutoff]:
        _hits.pop(key, None)


class AnonRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        try:
            path = request.url.path
            if (
                any(path.startswith(p) for p in ANON_PREFIXES)
                and not request.headers.get("authorization")
            ):
                now = time.monotonic()
                _evict_if_needed()
                if _over_limit(_client_key(request), now):
                    return JSONResponse(
                        status_code=429,
                        content={
                            "ok": False,
                            "error": "rate_limited",
                            "detail": (
                                "That's more requests than this endpoint serves "
                                "anonymously in a minute. Signing in raises the "
                                "limit; nothing here is being withheld."
                            ),
                            "retry_after_seconds": WINDOW_SECONDS,
                        },
                        headers={"Retry-After": str(WINDOW_SECONDS)},
                    )
        except Exception as exc:  # never let the limiter break a request
            log.warning("anon rate limit failed open: %s", exc)
        return await call_next(request)
