from __future__ import annotations

import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from ..core.config import settings
from ..core.rate_limit import rate_limit
from ..db import get_engine
from ..security.supabase_auth import decode_access_token, get_current_user_id

log = logging.getLogger(__name__)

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
        # 2026-05-17 — onboarding wizard retired. Mark new accounts as
        # onboarded immediately so AuthGate doesn't redirect them to the
        # (now-deleted) /onboarding route. The welcome card on the home
        # screen captures goal-setting + portfolio import inline instead.
        conn.execute(
            text(
                """
                INSERT INTO app_users (id, email, created_at, updated_at, last_seen_at, onboarding_done)
                VALUES (:id, :email, :ts, :ts, :ts, TRUE)
                ON CONFLICT (id) DO UPDATE SET
                  email = COALESCE(EXCLUDED.email, app_users.email),
                  updated_at = :ts,
                  last_seen_at = :ts,
                  onboarding_done = COALESCE(app_users.onboarding_done, TRUE)
                """
            ),
            {"id": user_id, "email": email, "ts": now_iso},
        )
        # Backfill any pre-existing row where onboarding_done was NULL
        # (mid-wizard abandonment from the old flow) so the user lands
        # on the home screen directly on their next visit.
        conn.execute(
            text(
                "UPDATE app_users SET onboarding_done = TRUE "
                "WHERE id = :id AND onboarding_done IS NULL"
            ),
            {"id": user_id},
        )

    # Send welcome email for brand-new users (non-blocking)
    if is_new and email:
        try:
            from ..engines.email_sender import send_welcome_email
            send_welcome_email(email)
        except Exception:
            pass

    # 2026-05-17 — every new account is Pro by default (indefinitely,
    # not a 14-day trial). The deleted /onboarding wizard used to
    # activate a trial; without it, new users hit Starter-only
    # restrictions on day-one features like /portfolio/xray (the
    # Portfolio Health card) and the Lead Analyst deep dives. Marketing
    # promises a no-strings tier upgrade, so we grant Pro outright.
    # `grant_default_pro` is idempotent and won't overwrite paid plans
    # or in-progress trials. Non-blocking on failure: the user can
    # still self-activate via /billing/trial/activate from the UI.
    if is_new:
        try:
            from ..engines.billing import grant_default_pro
            grant_default_pro(user_id)
        except Exception as e:
            log.warning("default Pro grant failed for %s: %s", user_id, e)


def backfill_app_users() -> dict:
    """Create app_users rows for portfolio_positions users who don't have one.

    Called once at startup. Doesn't set email (filled on next login via JWT).
    Safe to call repeatedly — uses INSERT ... ON CONFLICT DO NOTHING.
    """
    try:
        _ensure_app_users_table()
        engine = get_engine()
        now_iso = datetime.now(timezone.utc).isoformat()
        with engine.begin() as conn:
            # Find user_ids in portfolio_positions but not in app_users
            rows = conn.execute(text("""
                SELECT DISTINCT pp.user_id
                FROM portfolio_positions pp
                LEFT JOIN app_users au ON CAST(pp.user_id AS TEXT) = CAST(au.id AS TEXT)
                WHERE au.id IS NULL
                  AND pp.user_id NOT LIKE 'eval_%'
                  AND pp.qty > 0
            """)).fetchall()
            backfilled = 0
            for row in rows:
                uid = str(row[0])
                conn.execute(text("""
                    INSERT INTO app_users (id, email, created_at, updated_at, last_seen_at)
                    VALUES (:id, NULL, :ts, :ts, :ts)
                    ON CONFLICT (id) DO NOTHING
                """), {"id": uid, "ts": now_iso})
                backfilled += 1
        log.info("backfill_app_users: %d users backfilled", backfilled)
        return {"ok": True, "backfilled": backfilled}
    except Exception as e:
        log.warning("backfill_app_users failed: %s", e)
        return {"ok": False, "error": str(e)}


def _get_user_prefs(user_id: str) -> dict:
    """Read locale preferences + onboarding state from app_users."""
    try:
        with get_engine().connect() as conn:
            row = conn.execute(
                text(
                    "SELECT country_code, display_currency, locale, onboarding_done FROM app_users WHERE id = :uid"
                ),
                {"uid": user_id},
            ).fetchone()
        if row:
            return {
                "country_code": row[0] or "US",
                "display_currency": row[1] or "USD",
                "locale": row[2] or "en-US",
                "onboarding_done": bool(row[3]) if row[3] is not None else False,
            }
    except Exception:
        pass
    return {"country_code": "US", "display_currency": "USD", "locale": "en-US", "onboarding_done": False}


def _me_payload(user_id: str, authorization: str):
    try:
        parts = authorization.split(" ", 1)
        token = parts[1].strip() if len(parts) > 1 else ""
        if not token:
            return {"user_id": user_id, "email": None, "auth_provider": None,
                    "country_code": "US", "display_currency": "USD", "locale": "en-US"}
        payload = decode_access_token(token)
        email = payload.get("email")
        try:
            _touch_user(user_id, str(email) if email else None)
        except Exception:
            pass  # Don't fail /me if touch_user has a DB issue
        prefs = _get_user_prefs(user_id)
        return {
            "user_id": user_id,
            "email": email,
            "auth_provider": payload.get("app_metadata", {}).get("provider"),
            **prefs,
        }
    except HTTPException:
        raise
    except Exception as e:
        log.warning("/auth/me payload failed for %s: %s", user_id, e)
        return {"user_id": user_id, "email": None, "auth_provider": None,
                "country_code": "US", "display_currency": "USD", "locale": "en-US"}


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
    if "onboarding_done" in body:
        updates["onboarding_done"] = bool(body["onboarding_done"])

    if updates:
        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        updates["uid"] = user_id
        with get_engine().begin() as conn:
            conn.execute(
                text(f"UPDATE app_users SET {set_clause} WHERE id = :uid"),
                updates,
            )
    return _get_user_prefs(user_id)


@router.post("/auth/demo-session")
def demo_session():
    """
    Create a temporary demo user with a sample portfolio.
    Returns a JWT token (1 hour expiry) that authenticates as the demo user.
    Gated by DEMO_MODE_ENABLED env var (default "0").
    """
    import uuid
    import jwt as pyjwt

    if not settings.SUPABASE_JWT_SECRET:
        raise HTTPException(status_code=503, detail="Auth signing not configured")

    demo_enabled = settings.DEMO_MODE_ENABLED
    if not demo_enabled:
        raise HTTPException(status_code=403, detail="Demo mode is not enabled")

    demo_user_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    # Create the demo user in app_users
    _ensure_app_users_table()
    now_iso = now.isoformat()
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO app_users (id, email, is_demo, created_at, updated_at, last_seen_at)
                    VALUES (:id, :email, :is_demo, :ts, :ts, :ts)
                    """
                ),
                {
                    "id": demo_user_id,
                    "email": None,
                    "is_demo": True,
                    "ts": now_iso,
                },
            )
    except Exception as e:
        log.warning("Failed to create demo user row: %s", e)

    # Grant demo user a Pro trial so all features are accessible
    try:
        from ..engines.billing import create_trial
        trial_result = create_trial(demo_user_id, tier="pro", days=1)
        log.info("Demo trial for %s: %s", demo_user_id, trial_result)
    except Exception as e:
        log.warning("Failed to create demo trial: %s", e)

    # Seed demo portfolio
    from ..engines.demo_seeder import seed_demo_portfolio

    seed_result = seed_demo_portfolio(demo_user_id)
    log.info("Demo seed result for %s: %s", demo_user_id, seed_result)

    # Sign a JWT matching Supabase format (HS256)
    from datetime import timedelta

    payload = {
        "sub": demo_user_id,
        "aud": settings.SUPABASE_JWT_AUD,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
        "role": "authenticated",
        "is_demo": True,
    }
    token = pyjwt.encode(payload, settings.SUPABASE_JWT_SECRET, algorithm="HS256")

    return {
        "access_token": token,
        "user_id": demo_user_id,
        "expires_in": 3600,
        "is_demo": True,
        "seed": seed_result,
    }


class DeleteAccountRequest(BaseModel):
    confirmation: str


@router.post("/auth/delete-account", dependencies=[Depends(rate_limit("3/hour"))])
def delete_account(
    body: DeleteAccountRequest,
    user_id: str = Depends(get_current_user_id),
):
    """
    Permanently delete the authenticated user's account and all data.
    Requires confirmation field to equal "DELETE".
    """
    if not settings.ACCOUNT_DELETION_ENABLED:
        raise HTTPException(status_code=503, detail="Account deletion is not enabled")

    if body.confirmation != "DELETE":
        raise HTTPException(status_code=400, detail="Confirmation must be 'DELETE'")

    from ..engines.account import delete_user_account

    result = delete_user_account(user_id)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail="Account deletion failed")
    return result


@router.get("/auth/data-export", dependencies=[Depends(rate_limit("5/hour"))])
def data_export(user_id: str = Depends(get_current_user_id)):
    """GDPR Article 20 — return all data we hold for this user as JSON.

    Pre-beta legal review B5. Sensitive token columns (broker OAuth,
    Stripe IDs) are redacted so the user can share/audit the file
    without accidentally leaking credentials.
    """
    from fastapi.responses import JSONResponse
    from ..engines.data_export import export_user_data

    bundle = export_user_data(user_id)
    if not bundle.get("ok"):
        raise HTTPException(status_code=500, detail="Data export failed")
    headers = {
        "Content-Disposition": f'attachment; filename="dawo-export-{user_id}.json"',
    }
    return JSONResponse(content=bundle, headers=headers)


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
