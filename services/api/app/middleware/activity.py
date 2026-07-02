"""Minimal server-side activity logging for authenticated beta usage.

This is not a replacement for product analytics. It exists so operators can
answer "did this signed-in beta user use the app?" even when browser analytics
are denied or blocked. The logger intentionally avoids payloads, query strings,
raw IP addresses, emails, and per-symbol path values.
"""
from __future__ import annotations

import logging
import os
import re
from urllib.parse import unquote_plus

from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..security.supabase_auth import decode_access_token

log = logging.getLogger(__name__)

ACTIVITY_LOG_ENABLED = os.getenv("ACTIVITY_LOG_ENABLED", "1").lower() in {"1", "true", "yes"}

_SKIP_METHODS = {"OPTIONS"}
_SAFE_SEGMENT_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


def _header(request: Request, *names: str) -> str | None:
    for name in names:
        value = request.headers.get(name)
        if value:
            return value
    return None


def _clean(value: str | None, limit: int = 80) -> str | None:
    if not value:
        return None
    try:
        value = unquote_plus(str(value))
    except Exception:
        value = str(value)
    value = value.strip()
    if not value or value.lower() in {"unknown", "null", "none"}:
        return None
    return value[:limit]


def _runtime_region(request: Request) -> str | None:
    fly_region = _clean(_header(request, "fly-region"), 32)
    if fly_region:
        return fly_region
    vercel_id = _clean(_header(request, "x-vercel-id"), 80)
    if vercel_id and "::" in vercel_id:
        return vercel_id.split("::", 1)[0][:32]
    return vercel_id[:32] if vercel_id else None


def _geo(request: Request) -> tuple[str | None, str | None, str | None]:
    country = _clean(
        _header(
            request,
            "x-vercel-ip-country",
            "cf-ipcountry",
            "cloudfront-viewer-country",
            "x-country-code",
        ),
        8,
    )
    region = _clean(
        _header(
            request,
            "x-vercel-ip-country-region",
            "x-vercel-ip-region",
            "cf-region",
        ),
        80,
    )
    city = _clean(_header(request, "x-vercel-ip-city", "cf-ipcity"), 80)
    return country, region, city


def _fallback_route_template(path: str) -> str:
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "/"
    out = [parts[0]]
    if len(parts) > 1:
        second = parts[1]
        out.append(second if _SAFE_SEGMENT_RE.match(second) else "{param}")
    return "/" + "/".join(out)


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if isinstance(template, str) and template:
        return template[:200]
    return _fallback_route_template(request.url.path)[:200]


def _feature(route_template: str) -> str:
    parts = [p for p in route_template.split("/") if p]
    if not parts:
        return "root"
    first = parts[0].lower()
    if first == "engines" and len(parts) > 1:
        second = parts[1].lower()
        if second in {"analyst", "stock", "user", "ops", "valuation", "ipo"}:
            return f"engines:{second}"
    if first == "portfolio" and len(parts) > 1:
        second = parts[1].lower()
        if second in {"brokers", "tax", "watchlist", "actions", "goals"}:
            return f"portfolio:{second}"
    if first == "advisor" and len(parts) > 1:
        second = parts[1].lower()
        if second in {"chat", "brief"}:
            return f"advisor:{second}"
    return first[:80]


def _bearer_token(request: Request) -> str | None:
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        return None
    token = auth.split(" ", 1)[1].strip()
    return token or None


def _identity(request: Request) -> tuple[str | None, bool]:
    state_user_id = getattr(request.state, "user_id", None)
    if isinstance(state_user_id, str) and state_user_id:
        return state_user_id, bool(getattr(request.state, "is_demo", False))

    token = _bearer_token(request)
    if not token:
        return None, False
    try:
        payload = decode_access_token(token) or {}
        user_id = payload.get("sub")
        if not user_id:
            return None, False
        return normalize_user_id(str(user_id)), bool(payload.get("is_demo"))
    except Exception:
        return None, False


def _record_activity(
    *,
    user_id: str,
    feature: str,
    route_template: str,
    method: str,
    status_code: int | None,
    geo_country: str | None,
    geo_region: str | None,
    geo_city: str | None,
    runtime_region: str | None,
    is_demo: bool,
) -> None:
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO app_user_activity
                      (user_id, feature, route_template, method, status_code,
                       geo_country, geo_region, geo_city, runtime_region, is_demo)
                    VALUES
                      (:user_id, :feature, :route_template, :method, :status_code,
                       :geo_country, :geo_region, :geo_city, :runtime_region, :is_demo)
                    """
                ),
                {
                    "user_id": user_id,
                    "feature": feature,
                    "route_template": route_template,
                    "method": method,
                    "status_code": status_code,
                    "geo_country": geo_country,
                    "geo_region": geo_region,
                    "geo_city": geo_city,
                    "runtime_region": runtime_region,
                    "is_demo": bool(is_demo),
                },
            )
    except Exception as e:
        log.debug("activity log write failed (non-fatal): %s", e)


class ActivityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if not ACTIVITY_LOG_ENABLED:
            return response
        method = request.method.upper()
        if method in _SKIP_METHODS:
            return response

        user_id, is_demo = _identity(request)
        if not user_id:
            return response

        route_template = _route_template(request)
        geo_country, geo_region, geo_city = _geo(request)
        _record_activity(
            user_id=user_id,
            feature=_feature(route_template),
            route_template=route_template,
            method=method,
            status_code=getattr(response, "status_code", None),
            geo_country=geo_country,
            geo_region=geo_region,
            geo_city=geo_city,
            runtime_region=_runtime_region(request),
            is_demo=is_demo,
        )
        return response
