from __future__ import annotations

import logging

import jwt
from jwt import PyJWKClient
from fastapi import Header, HTTPException, Request
from sqlalchemy import text

from ..core.config import settings

log = logging.getLogger(__name__)


_jwk_client: PyJWKClient | None = None
_jwks_url_cache: str | None = None


# Phase DD2 Tier 3 — auth event logging. Wraps every write in try/except
# so an instrumentation failure never breaks an auth check. The eval
# eval_auth_session_health (G13) reads the resulting rows from
# auth_event_log to compute a 24h success rate.
def _log_auth_event(outcome: str, user_id: str | None, reason: str | None) -> None:
    try:
        # Lazy import — avoid circular import at module load time.
        from ..db import get_engine
        eng = get_engine()
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO auth_event_log (outcome, user_id, reason) "
                    "VALUES (:o, :u, :r)"
                ),
                {"o": outcome, "u": user_id, "r": (reason[:500] if reason else None)},
            )
    except Exception as e:
        # Never raise — instrumentation is fire-and-forget.
        log.debug("auth event log failed (non-fatal): %s", e)


def _get_jwk_client() -> PyJWKClient:
    global _jwk_client, _jwks_url_cache
    if not settings.SUPABASE_URL:
        raise HTTPException(status_code=503, detail="Supabase auth is not configured")

    jwks_url = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"
    if _jwk_client is None or _jwks_url_cache != jwks_url:
        _jwk_client = PyJWKClient(jwks_url)
        _jwks_url_cache = jwks_url
    return _jwk_client


def _extract_bearer_token(authorization: str | None) -> str | None:
    raw = (authorization or "").strip()
    if not raw:
        return None
    if not raw.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization header format")
    token = raw.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    return token


def decode_access_token(token: str) -> dict:
    try:
        header = jwt.get_unverified_header(token) or {}
        alg = str(header.get("alg") or "").upper()
        if alg.startswith("HS"):
            if not settings.SUPABASE_JWT_SECRET:
                raise HTTPException(
                    status_code=503,
                    detail="SUPABASE_JWT_SECRET is required to validate HS* Supabase tokens",
                )
            return jwt.decode(
                token,
                settings.SUPABASE_JWT_SECRET,
                algorithms=[alg],
                audience=settings.SUPABASE_JWT_AUD,
                options={"verify_exp": True},
            )

        # Default Supabase asymmetric mode (RS256 via JWKS)
        if not alg:
            raise HTTPException(status_code=401, detail="Invalid token: missing alg header")
        signing_key = _get_jwk_client().get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            signing_key,
            algorithms=[alg],
            audience=settings.SUPABASE_JWT_AUD,
            options={"verify_exp": True},
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


def user_id_from_authorization(
    authorization: str | None,
    *,
    required: bool,
    request: Request | None = None,
) -> str | None:
    try:
        token = _extract_bearer_token(authorization)
    except HTTPException as exc:
        # Malformed Authorization header — invalid_token outcome.
        _log_auth_event("invalid_token", None, str(getattr(exc, "detail", "")))
        raise
    if token is None:
        if required:
            _log_auth_event("missing_token", None, "missing bearer header")
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        return None

    try:
        payload = decode_access_token(token)
    except HTTPException as exc:
        # Decode failure — could be expired, signature, config, etc. Try
        # to classify into a small enum based on the detail text.
        detail = str(getattr(exc, "detail", "") or "")
        outcome = "invalid_token"
        if exc.status_code == 503:
            outcome = "config_error"
        elif "expired" in detail.lower():
            outcome = "expired"
        _log_auth_event(outcome, None, detail)
        raise
    user_id = payload.get("sub")
    if not user_id:
        _log_auth_event("invalid_token", None, "Token missing sub")
        raise HTTPException(status_code=401, detail="Token missing sub")
    if request is not None:
        try:
            request.state.user_id = str(user_id)
            request.state.is_demo = bool(payload.get("is_demo"))
        except Exception:
            pass
    _log_auth_event("success", str(user_id), None)
    return str(user_id)


def get_current_user_id(
    request: Request,
    authorization: str = Header(default=""),
) -> str:
    """
    Expects: Authorization: Bearer <supabase_access_token>
    Returns: user_id (sub)
    """
    user_id = user_id_from_authorization(authorization, required=True, request=request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    return user_id
