from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header
from sqlalchemy import text

from ..core.config import settings
from ..core.rate_limit import rate_limit
from ..db import get_engine
from ..security.supabase_auth import decode_access_token, get_current_user_id

router = APIRouter(tags=["auth"])


def _ensure_app_users_table() -> None:
    engine = get_engine()
    ts_type = "TEXT" if engine.dialect.name == "sqlite" else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if engine.dialect.name == "sqlite" else "now()"
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS app_users (
                    id TEXT PRIMARY KEY,
                    email TEXT,
                    created_at {ts_type} NOT NULL DEFAULT {now_expr},
                    updated_at {ts_type} NOT NULL DEFAULT {now_expr},
                    last_seen_at {ts_type} NOT NULL DEFAULT {now_expr}
                )
                """
            )
        )


def _touch_user(user_id: str, email: str | None) -> None:
    _ensure_app_users_table()
    now_iso = datetime.now(timezone.utc).isoformat()
    is_new = False
    with get_engine().begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM app_users WHERE id = :id"), {"id": user_id}
        ).fetchone()
        is_new = existing is None
        conn.execute(
            text(
                """
                INSERT INTO app_users (id, email, created_at, updated_at, last_seen_at)
                VALUES (:id, :email, :ts, :ts, :ts)
                ON CONFLICT (id) DO UPDATE SET
                  email = COALESCE(EXCLUDED.email, app_users.email),
                  updated_at = :ts,
                  last_seen_at = :ts
                """
            ),
            {"id": user_id, "email": email, "ts": now_iso},
        )

    # Send welcome email for brand-new users (non-blocking)
    if is_new and email:
        try:
            from ..engines.email_sender import send_welcome_email
            send_welcome_email(email)
        except Exception:
            pass


def _get_user_prefs(user_id: str) -> dict:
    """Read locale preferences from app_users."""
    try:
        with get_engine().connect() as conn:
            row = conn.execute(
                text(
                    "SELECT country_code, display_currency, locale FROM app_users WHERE id = :uid"
                ),
                {"uid": user_id},
            ).fetchone()
        if row:
            return {
                "country_code": row[0] or "US",
                "display_currency": row[1] or "USD",
                "locale": row[2] or "en-US",
            }
    except Exception:
        pass
    return {"country_code": "US", "display_currency": "USD", "locale": "en-US"}


def _me_payload(user_id: str, authorization: str):
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_access_token(token)
    email = payload.get("email")
    _touch_user(user_id, str(email) if email else None)
    prefs = _get_user_prefs(user_id)
    return {
        "user_id": user_id,
        "email": email,
        "auth_provider": payload.get("app_metadata", {}).get("provider"),
        **prefs,
    }


@router.get("/auth/me", dependencies=[Depends(rate_limit("30/minute"))])
def me(
    user_id: str = Depends(get_current_user_id),
    authorization: str = Header(default="", alias="Authorization"),
):
    return _me_payload(user_id=user_id, authorization=authorization)


@router.get("/me", include_in_schema=False)
def me_legacy(
    user_id: str = Depends(get_current_user_id),
    authorization: str = Header(default="", alias="Authorization"),
):
    return _me_payload(user_id=user_id, authorization=authorization)


_VALID_CURRENCIES = {"USD", "GBP", "EUR"}
_VALID_COUNTRIES = {"US", "GB", "DE", "FR", "NL", "IE", "AT", "BE", "ES", "IT", "PT", "FI", "LU"}


@router.patch("/auth/preferences")
def update_preferences(
    body: dict,
    user_id: str = Depends(get_current_user_id),
):
    """Update user locale preferences (country_code, display_currency, locale)."""
    updates: dict = {}
    if "country_code" in body:
        cc = str(body["country_code"]).upper()
        if cc in _VALID_COUNTRIES:
            updates["country_code"] = cc
    if "display_currency" in body:
        dc = str(body["display_currency"]).upper()
        if dc in _VALID_CURRENCIES:
            updates["display_currency"] = dc
    if "locale" in body:
        loc = str(body["locale"]).strip()
        if 2 <= len(loc) <= 10:
            updates["locale"] = loc

    if updates:
        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        updates["uid"] = user_id
        with get_engine().begin() as conn:
            conn.execute(
                text(f"UPDATE app_users SET {set_clause} WHERE id = :uid"),
                updates,
            )
    return _get_user_prefs(user_id)


@router.get("/auth/login-methods")
def login_methods():
    return {
        "require_user_login": settings.REQUIRE_USER_LOGIN,
        "supabase_configured": bool(settings.SUPABASE_URL),
        "supported_methods": [
            "supabase_email_password",
            "supabase_oauth",
        ],
    }
