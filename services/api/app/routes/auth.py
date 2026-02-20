from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header
from sqlalchemy import text

from ..core.config import settings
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
    with get_engine().begin() as conn:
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


def _me_payload(user_id: str, authorization: str):
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_access_token(token)
    email = payload.get("email")
    _touch_user(user_id, str(email) if email else None)
    return {
        "user_id": user_id,
        "email": email,
        "auth_provider": payload.get("app_metadata", {}).get("provider"),
    }


@router.get("/auth/me")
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


@router.get("/auth/login-methods")
def login_methods():
    return {
        "require_user_login": settings.REQUIRE_USER_LOGIN,
        "allow_insecure_user_id_header": settings.ALLOW_INSECURE_USER_ID_HEADER,
        "supabase_configured": bool(settings.SUPABASE_URL),
        "jwt_audience": settings.SUPABASE_JWT_AUD,
        "hs_jwt_secret_configured": bool(settings.SUPABASE_JWT_SECRET),
        "allow_internal_job_bypass": settings.ALLOW_INTERNAL_JOB_BYPASS,
        "supported_methods": [
            "supabase_email_password",
            "supabase_oauth",
            "internal_job_token_bypass",
        ],
    }
