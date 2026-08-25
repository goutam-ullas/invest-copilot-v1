from __future__ import annotations

import re
from fastapi import Header, HTTPException, Depends, Request

from .config import settings
from ..security.supabase_auth import user_id_from_authorization


_SAFE_USER_RE = re.compile(r"[^a-zA-Z0-9_.:@-]+")


def normalize_user_id(user_id: str | None) -> str:
    raw = (user_id or "").strip()
    if not raw:
        raw = settings.DEFAULT_USER_ID
    safe = _SAFE_USER_RE.sub("_", raw)[:128].strip("._-")
    return safe or settings.DEFAULT_USER_ID


def get_request_user_id(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_internal_job_token: str | None = Header(default=None, alias="X-Internal-Job-Token"),
    x_internal_job_user: str | None = Header(default=None, alias="X-Internal-Job-User"),
) -> str:
    # Internal backend/scheduler bypass (explicitly disabled by default).
    if x_internal_job_token:
        if not settings.ALLOW_INTERNAL_JOB_BYPASS:
            raise HTTPException(status_code=403, detail="Internal job bypass is disabled")
        if x_internal_job_token != settings.INTERNAL_JOB_TOKEN:
            raise HTTPException(status_code=403, detail="Invalid internal job token")
        return normalize_user_id(x_internal_job_user or settings.DEFAULT_USER_ID)

    # Identity from verified user token (when present).
    auth_user_id = user_id_from_authorization(
        authorization,
        required=False,
        request=request,
    )
    if auth_user_id:
        normalized_auth = normalize_user_id(auth_user_id)
        request.state.user_id = normalized_auth
        if x_user_id:
            normalized_header = normalize_user_id(x_user_id)
            if normalized_header != normalized_auth:
                raise HTTPException(
                    status_code=403,
                    detail="X-User-Id does not match authenticated user",
                )
        return normalized_auth

    # Service-key mode: allow trusted backend calls without user JWT.
    if settings.REQUIRE_USER_LOGIN:
        if settings.ENABLE_AUTH and x_api_key and x_api_key == settings.SERVICE_API_KEY:
            return normalize_user_id(x_user_id or settings.DEFAULT_USER_ID)
        raise HTTPException(status_code=401, detail="Missing Bearer token")

    # Legacy/dev fallback for service-only environments.
    if settings.ALLOW_INSECURE_USER_ID_HEADER:
        return normalize_user_id(x_user_id)

    # If strict login is disabled and no header fallback is allowed, use the service default scope.
    return normalize_user_id(settings.DEFAULT_USER_ID)


# 2-tier model: starter and pro. Legacy 'investor' maps to 'pro' (rank 1).
_TIER_ORDER = {"starter": 0, "investor": 1, "pro": 1}


def _demo_reads_as_free() -> bool:
    """True when demo sessions should be treated as the free tier (pricing v2)."""
    try:
        from ..engines.entitlements import pricing_v2_enabled
        return pricing_v2_enabled()
    except Exception:
        return False  # fail toward today's behaviour


def require_plan(min_tier: str, *, v2_free: bool = False):
    """
    FastAPI dependency factory. Returns a dependency that enforces a minimum plan tier.

    Usage:
        @router.get("/some-feature")
        async def endpoint(user_id: str = Depends(require_plan("investor"))):
            ...

    Raises HTTP 403 with upgrade_required if user is below min_tier.
    When PLAN_GATING_ENABLED=False, all users pass through (dev mode).
    """
    def _check(
        user_id: str = Depends(get_authenticated_user_id),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> str:
        if not settings.PLAN_GATING_ENABLED:
            return user_id
        # Pricing v2 moves the line: stock research — the part a general model
        # most nearly approximates — comes out from behind the paywall, and the
        # work with no free substitute (the transition path, portfolio tax,
        # exports) goes behind it. `v2_free=True` marks a gate that only exists
        # under the old model; the endpoint is still bounded, but by how many
        # positions the free record carries rather than by a plan check here.
        if v2_free:
            try:
                from ..engines.entitlements import pricing_v2_enabled
                if pricing_v2_enabled():
                    return user_id
            except Exception:
                pass  # fall through to the plan check
        # 2026-05-17 — bypass plan gating for demo sessions. The JWT
        # carries `is_demo: True` for users on the demo flow; they're
        # ephemeral, never persist to user_subscriptions, and should
        # see the full Pro experience without a DB lookup.
        if authorization:
            try:
                from ..security.supabase_auth import decode_access_token
                parts = authorization.split(" ", 1)
                token = parts[1].strip() if len(parts) > 1 else ""
                if token:
                    payload = decode_access_token(token) or {}
                    # Under v2 a demo session is a *free* account, not a free
                    # Pro one. Granting demo full Pro made signing up a
                    # downgrade — the most generous Dawo was the one that
                    # forgets you — which is the opposite of what the first
                    # session should teach. Falling through here lands on the
                    # tier check below, which reads demo as free.
                    if payload.get("is_demo") and not _demo_reads_as_free():
                        return user_id
            except Exception:
                pass  # Fall through to DB-backed plan check
        try:
            from ..engines.billing import get_user_plan
            plan = get_user_plan(user_id)
            status = plan.get("status", "active")
            if status in ("cancelled", "past_due"):
                effective_tier = "starter"
            else:
                effective_tier = plan.get("tier", "starter")
            user_rank = _TIER_ORDER.get(effective_tier, 0)
            required_rank = _TIER_ORDER.get(min_tier, 0)
            if user_rank < required_rank:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "detail": "upgrade_required",
                        "required_tier": min_tier,
                        "current_tier": effective_tier,
                        "upgrade_url": "/pricing",
                    },
                )
        except HTTPException:
            raise
        except Exception:
            pass  # On error, let through — never block user due to billing system failure
        return user_id

    return _check


def get_authenticated_user_id(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    """
    Strict user identity resolution for user-scoped API endpoints.
    Requires a valid Bearer token and never falls back to service/default scope.
    """
    auth_user_id = user_id_from_authorization(
        authorization,
        required=True,
        request=request,
    )
    normalized_auth = normalize_user_id(auth_user_id)
    request.state.user_id = normalized_auth
    if x_user_id:
        normalized_header = normalize_user_id(x_user_id)
        if normalized_header != normalized_auth:
            raise HTTPException(
                status_code=403,
                detail="X-User-Id does not match authenticated user",
            )
    return normalized_auth
