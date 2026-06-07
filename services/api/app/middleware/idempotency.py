"""IdempotencyMiddleware — dedupe retried POST mutations.

When a client (e.g. apps/web's fetchWithTimeout) sends a mutation with an
`Idempotency-Key` header, this middleware:

  1. On first arrival: forwards the request to the route handler, then
     caches the response (status + body) keyed by (user_id, method, path,
     Idempotency-Key).
  2. On second arrival of the same key within TTL: replays the cached
     response without re-executing the route. The frontend's retry logic
     can therefore retry POSTs safely — the server-side side effect
     happens exactly once.

Scope: only POST / PUT / PATCH / DELETE with a present, non-empty
Idempotency-Key. GETs and methods without the header bypass the cache
entirely.

TTL: rows older than IDEMPOTENCY_TTL_SECONDS (default 600s / 10 min) are
treated as expired and pruned. The middleware writes are best-effort —
if the DB write fails the original response is still returned (we never
break the user-facing flow for telemetry).

Streaming endpoints (advisor/stream, advisor/analysis-stream) are
explicitly skipped: SSE responses can't be cached meaningfully.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse
from starlette.types import ASGIApp

from ..db import get_engine

log = logging.getLogger(__name__)

# In-memory feature flag so we can disable without redeploying.
import os
IDEMPOTENCY_ENABLED = os.getenv("IDEMPOTENCY_ENABLED", "1").lower() in ("1", "true", "yes")
IDEMPOTENCY_TTL_SECONDS = int(os.getenv("IDEMPOTENCY_TTL_SECONDS", "600"))

# Routes that MUST NOT be cached (SSE streams, anything with side effects
# that should always re-execute).
_SKIP_PATHS = (
    "/advisor/stream",
    "/advisor/analysis-stream",
    # The create-key response carries a ONE-TIME plaintext API key — it must
    # never be persisted to the idempotency cache. (startswith match also
    # covers DELETE /auth/api-keys/{id}, which is harmless.)
    "/auth/api-keys",
)

_RETRIABLE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _cache_key(user_id: Optional[str], method: str, path: str, idem_key: str) -> str:
    raw = f"{user_id or 'anon'}|{method}|{path}|{idem_key}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _user_id_from_request(request: Request) -> Optional[str]:
    # Try the resolved user from auth dependencies if it landed in
    # request.state (some routes do this). Otherwise fall back to a
    # quick decode of the Bearer token's `sub` claim — we don't need
    # full verification here, only a stable per-user partition.
    uid = getattr(request.state, "user_id", None)
    if isinstance(uid, str) and uid:
        return uid
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        return None
    token = auth.split(" ", 1)[1].strip()
    # Decode JWT payload without verification — we only use this for the
    # dedupe partition key; auth itself is enforced by the route handler.
    try:
        import base64
        payload_b64 = token.split(".")[1]
        # JWT base64url, may lack padding
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(decoded)
        return str(payload.get("sub") or payload.get("user_id") or "anon")
    except Exception:
        return None


def _lookup_cached(cache_key: str) -> Optional[tuple[int, str]]:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                row = conn.execute(text(
                    "SELECT status_code, response_body, created_at FROM idempotency_cache "
                    "WHERE cache_key = :k"
                ), {"k": cache_key}).fetchone()
                if not row:
                    return None
                # SQLite stores timestamps as text; parse with datetime.
                try:
                    created = datetime.fromisoformat(str(row[2]))
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                except Exception:
                    return None
                age = (datetime.now(timezone.utc) - created).total_seconds()
                if age > IDEMPOTENCY_TTL_SECONDS:
                    return None
                return (int(row[0]), str(row[1] or ""))
            # PostgreSQL — use server-side age check
            row = conn.execute(text(
                "SELECT status_code, response_body FROM idempotency_cache "
                "WHERE cache_key = :k AND created_at > now() - (:ttl || ' seconds')::interval"
            ), {"k": cache_key, "ttl": IDEMPOTENCY_TTL_SECONDS}).fetchone()
            if not row:
                return None
            return (int(row[0]), str(row[1] or ""))
    except Exception as e:
        log.warning("idempotency lookup failed (non-blocking): %s", e)
        return None


def _store_cached(cache_key: str, user_id: Optional[str], method: str, path: str,
                   status_code: int, body_bytes: bytes) -> None:
    try:
        body_text = body_bytes.decode("utf-8", errors="replace") if body_bytes else ""
        # Cap stored body to 64 KB — defensive against huge responses.
        if len(body_text) > 65_536:
            return
        eng = get_engine()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                conn.execute(text(
                    "INSERT OR REPLACE INTO idempotency_cache "
                    "(cache_key, user_id, method, path, status_code, response_body, created_at) "
                    "VALUES (:k, :u, :m, :p, :s, :b, CURRENT_TIMESTAMP)"
                ), {"k": cache_key, "u": user_id, "m": method, "p": path,
                    "s": status_code, "b": body_text})
            else:
                conn.execute(text(
                    "INSERT INTO idempotency_cache "
                    "(cache_key, user_id, method, path, status_code, response_body, created_at) "
                    "VALUES (:k, :u, :m, :p, :s, :b, now()) "
                    "ON CONFLICT (cache_key) DO UPDATE SET "
                    "status_code=EXCLUDED.status_code, response_body=EXCLUDED.response_body, "
                    "created_at=now()"
                ), {"k": cache_key, "u": user_id, "m": method, "p": path,
                    "s": status_code, "b": body_text})
            conn.commit()
    except Exception as e:
        log.warning("idempotency store failed (non-blocking): %s", e)


class IdempotencyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not IDEMPOTENCY_ENABLED:
            return await call_next(request)
        method = request.method.upper()
        if method not in _RETRIABLE_METHODS:
            return await call_next(request)
        idem_key = (
            request.headers.get("Idempotency-Key")
            or request.headers.get("idempotency-key")
            or ""
        ).strip()
        if not idem_key:
            return await call_next(request)
        path = request.url.path
        if any(path.startswith(p) for p in _SKIP_PATHS):
            return await call_next(request)
        user_id = _user_id_from_request(request)
        ck = _cache_key(user_id, method, path, idem_key)

        # Replay if cached.
        cached = _lookup_cached(ck)
        if cached is not None:
            status, body = cached
            return Response(
                content=body.encode("utf-8") if isinstance(body, str) else body,
                status_code=status,
                media_type="application/json",
                headers={"X-Idempotency-Replay": "1"},
            )

        # Execute and capture body to cache.
        response = await call_next(request)
        try:
            body_bytes = b""
            async for chunk in response.body_iterator:
                body_bytes += chunk
            # Only cache 2xx and 4xx (deterministic). 5xx is treated as
            # transient — caller should retry rather than replay a server
            # error from the cache.
            if 200 <= response.status_code < 300 or 400 <= response.status_code < 500:
                _store_cached(ck, user_id, method, path, response.status_code, body_bytes)
            # Rebuild the response (body_iterator was consumed).
            return Response(
                content=body_bytes,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type,
            )
        except Exception as e:
            log.warning("idempotency body capture failed: %s", e)
            return response
