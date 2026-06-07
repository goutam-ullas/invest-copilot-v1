# app/security/api_key_auth.py
"""Composite auth for the programmatic tools API (MCP / CLI).

Resolves identity from EITHER a per-user `X-Dawo-Key` API key OR a Supabase
Bearer JWT, then enforces Pro. Pro is re-checked LIVE on every request, so a
plan downgrade after a key is minted immediately revokes tool access. On the
key path, billing failures FAIL CLOSED (403) — never silently grant headless
Pro access. (Dependency layer raises HTTPException by FastAPI convention; only
engine functions must never raise.)
"""
from __future__ import annotations

import logging

from fastapi import Header, HTTPException

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..engines.billing import is_plan_at_least
from .supabase_auth import decode_access_token, user_id_from_authorization

log = logging.getLogger(__name__)


def resolve_user_from_request(x_dawo_key: str | None, authorization: str | None) -> str | None:
    """X-Dawo-Key API key (if present + enabled) else Supabase Bearer JWT → user_id."""
    if x_dawo_key and settings.USER_API_KEYS_ENABLED:
        from ..engines.api_key_engine import verify_key
        uid = verify_key(x_dawo_key.strip())
        if not uid:
            raise HTTPException(status_code=401, detail="invalid_api_key")
        return uid
    return user_id_from_authorization(authorization, required=False)


def require_pro_via_key_or_jwt(
    x_dawo_key: str | None = Header(default=None, alias="X-Dawo-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    """FastAPI dependency for /engines/tools/*: API-key OR JWT identity → Pro."""
    user_id = resolve_user_from_request(x_dawo_key, authorization)
    if not user_id:
        raise HTTPException(status_code=401, detail="Missing Dawo API key or Bearer token")
    user_id = normalize_user_id(user_id)
    if not settings.PLAN_GATING_ENABLED:
        return user_id
    # Demo-JWT parity with require_plan (JWT path only).
    if authorization and not x_dawo_key:
        try:
            payload = decode_access_token(authorization.split(" ", 1)[1].strip()) or {}
            if payload.get("is_demo"):
                return user_id
        except Exception:
            pass
    try:
        ok = is_plan_at_least(user_id, "pro")
    except Exception:
        # Fail CLOSED on the programmatic path (don't grant headless Pro on a billing outage).
        raise HTTPException(status_code=403, detail={"detail": "plan_check_unavailable"})
    if not ok:
        raise HTTPException(status_code=403, detail={"detail": "upgrade_required", "required_tier": "pro"})
    return user_id
