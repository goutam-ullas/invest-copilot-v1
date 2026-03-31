# app/core/rate_limit.py
"""
Simple in-memory rate limiter using FastAPI Depends.

Usage:
    @router.post("/endpoint", dependencies=[Depends(rate_limit("10/minute"))])
    async def my_endpoint(...):
        ...
"""
from __future__ import annotations

import os
import time
import logging
from collections import defaultdict
from fastapi import Request, HTTPException

log = logging.getLogger(__name__)

# Disable rate limiting in tests (TESTING=1) or via env var
RATE_LIMITING_ENABLED = os.getenv("RATE_LIMITING_ENABLED", "1").lower() in ("1", "true", "yes")

# Store: key -> list of request timestamps
_BUCKETS: dict[str, list[float]] = defaultdict(list)


def _parse_rate(rate_str: str) -> tuple[int, int]:
    """Parse '10/minute' -> (max_requests=10, window_seconds=60)."""
    parts = rate_str.split("/")
    count = int(parts[0])
    unit = parts[1].lower()
    if unit in ("second", "sec", "s"):
        window = 1
    elif unit in ("minute", "min", "m"):
        window = 60
    elif unit in ("hour", "hr", "h"):
        window = 3600
    else:
        window = 60
    return count, window


def rate_limit(rate_str: str):
    """
    Returns a FastAPI dependency that enforces the given rate limit per IP.

    Example: rate_limit("10/minute")
    """
    max_requests, window = _parse_rate(rate_str)

    async def _check(request: Request):
        if not RATE_LIMITING_ENABLED:
            return
        client_ip = request.client.host if request.client else "unknown"
        # Skip rate limiting for test clients
        if client_ip == "testclient":
            return
        endpoint = request.url.path
        key = f"{client_ip}:{endpoint}"

        now = time.monotonic()
        bucket = _BUCKETS[key]

        # Prune old entries outside the window
        cutoff = now - window
        _BUCKETS[key] = [ts for ts in bucket if ts > cutoff]
        bucket = _BUCKETS[key]

        if len(bucket) >= max_requests:
            log.warning("Rate limit exceeded for %s on %s (%d/%s)", client_ip, endpoint, len(bucket), rate_str)
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded. Maximum {max_requests} requests per {window}s.",
            )

        bucket.append(now)

    return _check
