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


def _touch_user(user_id: str, email: str | None, is_demo: bool = False) -> None:
    # 2026-05-17 — the actual app_users schema has columns:
    #   id (uuid), email, created_at, country_code, display_currency,
    #   locale, is_demo, onboarding_done, onboarding_reminder_sent_at,
    #   email_optout, email_optout_at
    # The previous INSERT referenced `updated_at` + `last_seen_at` which
    # don't exist on the production table — every call threw silently,
    # caught by the outer try/except in `_me_payload`. Result: app_users
    # never gained rows. Use only the columns that actually exist.
    #
    # 2026-07-30 — `is_demo` is now written from the JWT claim. This is the
    # path that created the 576 unflagged demo rows: /auth/demo-session mints
    # the UUID but writes nothing, then the demo client's first /auth/me lands
    # here and inserted a row indistinguishable from a customer. The flag is
    # sticky-true on conflict — a demo UUID is ephemeral and never re-issued to
    # a real person, so it can only ever have been a demo session.
    is_new = False
    with get_engine().begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM app_users WHERE id = :id"), {"id": user_id}
        ).fetchone()
        is_new = existing is None
        conn.execute(
            text(
                """
                INSERT INTO app_users (id, email, onboarding_done, is_demo)
                VALUES (:id, :email, TRUE, :is_demo)
                ON CONFLICT (id) DO UPDATE SET
                  email = COALESCE(EXCLUDED.email, app_users.email),
                  onboarding_done = COALESCE(app_users.onboarding_done, TRUE),
                  is_demo = COALESCE(app_users.is_demo, FALSE) OR EXCLUDED.is_demo
                """
            ),
            {"id": user_id, "email": email, "is_demo": bool(is_demo)},
        )

    if is_demo:
        # Demo sessions are not customers: no welcome email (they have no
        # address anyway) and no default-Pro grant. The grant is what wrote
        # ~28 orphan `user_subscriptions` rows for ephemeral UUIDs that
        # `subscription_cleanup` then had to delete nightly. Plan gating for
        # demo already bypasses via the `is_demo` JWT claim (see require_plan).
        try:
            from ..core.demo_users import mark_demo
            mark_demo(user_id)
        except Exception:
            pass
        return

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
            # 2026-07-30 — carry demo-ness through. This backfill is where 268
            # of the 576 unflagged rows came from (one boot on 2026-07-03): it
            # inserts an email-less row for anyone holding positions, and the
            # overwhelming majority of position-holders are demo sessions. The
            # seeder writes `source='demo'` on an account_id of `DEMO-<uuid8>`
            # (demo_seeder.seed_demo_portfolio), so demo-ness is derivable from
            # the positions themselves rather than guessed from a null email.
            rows = conn.execute(text("""
                SELECT pp.user_id,
                       MAX(CASE WHEN pp.source = 'demo'
                                  OR pp.account_id LIKE 'DEMO-%' THEN 1 ELSE 0 END) AS is_demo
                FROM portfolio_positions pp
                LEFT JOIN app_users au ON CAST(pp.user_id AS TEXT) = CAST(au.id AS TEXT)
                WHERE au.id IS NULL
                  AND pp.user_id NOT LIKE 'eval_%'
                  AND pp.qty > 0
                GROUP BY pp.user_id
            """)).fetchall()
            backfilled = 0
            skipped = 0
            for row in rows:
                uid = str(row[0])
                uid_is_demo = bool(row[1])
                # NOTE: the production app_users table has neither `updated_at`
                # nor `last_seen_at` (see _touch_user comment above — verified
                # against prod 2026-07-03). Insert only columns that exist, or
                # this backfill silently no-ops on every boot.
                #
                # `id` is a uuid column on prod, but portfolio_positions can
                # hold non-uuid ids (e.g. `demoverify-*` ephemeral users). A
                # bad cast raises and, inside this single transaction, would
                # poison the whole batch — so wrap each insert in a savepoint
                # and skip the offenders instead of losing all 269 backfills.
                try:
                    with conn.begin_nested():
                        conn.execute(text("""
                            INSERT INTO app_users (id, email, created_at, is_demo)
                            VALUES (:id, NULL, :ts, :is_demo)
                            ON CONFLICT (id) DO NOTHING
                        """), {"id": uid, "ts": now_iso, "is_demo": uid_is_demo})
                    backfilled += 1
                except Exception as e:
                    skipped += 1
                    log.warning("backfill_app_users: skipping %s: %s", uid, e)
        log.info(
            "backfill_app_users: %d users backfilled, %d skipped",
            backfilled, skipped,
        )
        return {"ok": True, "backfilled": backfilled, "skipped": skipped}
    except Exception as e:
        log.warning("backfill_app_users failed: %s", e)
        return {"ok": False, "error": str(e)}


_PREF_DEFAULTS = {
    "country_code": "US", "display_currency": "USD", "locale": "en-US",
    "onboarding_done": False, "notify_cadence": "weekly", "notify_depth": "concise",
    "email_optout": False,
}


def _get_user_prefs(user_id: str) -> dict:
    """Read locale + notification preferences + onboarding state from app_users."""
    try:
        with get_engine().connect() as conn:
            row = conn.execute(
                text(
                    "SELECT country_code, display_currency, locale, onboarding_done, "
                    "notify_cadence, notify_depth, email_optout FROM app_users WHERE id = :uid"
                ),
                {"uid": user_id},
            ).fetchone()
        if row:
            return {
                "country_code": row[0] or "US",
                "display_currency": row[1] or "USD",
                "locale": row[2] or "en-US",
                "onboarding_done": bool(row[3]) if row[3] is not None else False,
                "notify_cadence": row[4] or "weekly",
                "notify_depth": row[5] or "concise",
                "email_optout": bool(row[6]) if row[6] is not None else False,
            }
    except Exception:
        pass
    return dict(_PREF_DEFAULTS)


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
            _touch_user(
                user_id,
                str(email) if email else None,
                is_demo=bool(payload.get("is_demo")),
            )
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


_VALID_CURRENCIES = {
    "USD", "GBP", "EUR", "CHF", "CAD", "AUD", "NZD", "JPY", "SGD",
    "HKD", "INR", "SEK", "DKK", "NOK",
}
_VALID_COUNTRIES = {
    "US", "GB", "DE", "FR", "NL", "IE", "AT", "BE", "ES", "IT", "PT",
    "FI", "LU", "CH", "CA", "AU", "NZ", "JP", "SG", "HK", "IN", "SE",
    "DK", "NO", "PL", "CZ", "GR", "HU", "RO", "AE", "ZA", "BR", "MX",
}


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
    # Notification preferences (the calm middle-ground). Cadence governs the
    # email summary; depth its verbosity; email_optout pauses all email.
    if "notify_cadence" in body:
        nc = str(body["notify_cadence"]).lower()
        if nc in ("daily", "weekly", "off"):
            updates["notify_cadence"] = nc
    if "notify_depth" in body:
        nd = str(body["notify_depth"]).lower()
        if nd in ("concise", "detailed"):
            updates["notify_depth"] = nd
    if "email_optout" in body:
        updates["email_optout"] = bool(body["email_optout"])

    if updates:
        set_parts = [f"{k} = :{k}" for k in updates]
        params = dict(updates)
        # Keep the CAN-SPAM audit timestamp consistent with the unsubscribe-link
        # path (email_sender.mark_email_opted_out): stamp on opt-out, clear on
        # re-opt-in. The toggle is user-initiated in their own settings.
        if "email_optout" in updates:
            set_parts.append("email_optout_at = :email_optout_at")
            params["email_optout_at"] = (
                datetime.now(timezone.utc).isoformat() if updates["email_optout"] else None
            )
        params["uid"] = user_id
        with get_engine().begin() as conn:
            conn.execute(
                text(f"UPDATE app_users SET {', '.join(set_parts)} WHERE id = :uid"),
                params,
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

    # 2026-05-17 — retired the app_users + user_subscriptions writes
    # for demo sessions. Both wrote rows for the ephemeral demo UUID
    # that were never cleaned up (222 orphan user_subscriptions rows
    # accumulated since March). Plan gating now bypasses for demo
    # sessions via the `is_demo: True` JWT claim (see require_plan
    # in core/user_scope.py). The app_users write was also broken —
    # it referenced columns that don't exist in the live schema.

    # 2026-07-30 — write the identity row, and *only* the identity row.
    # The retired version above also created a subscription; this one inserts
    # nothing but `id` + `is_demo=TRUE`, so the session is attributable from
    # the moment it exists rather than from its first /auth/me (a session that
    # never calls /auth/me previously left demo positions attached to no
    # app_users row at all). Non-blocking: a demo must still start if this
    # fails, in which case _touch_user sets the same flag on first /auth/me.
    #
    # `onboarding_done` is set here too, not left to the column default:
    # _touch_user's conflict clause is COALESCE(existing, TRUE), which keeps an
    # existing FALSE forever, so defaulting it would push demo sessions into
    # the onboarding flow they have never seen.
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO app_users (id, is_demo, onboarding_done)
                    VALUES (:id, TRUE, TRUE)
                    ON CONFLICT (id) DO UPDATE SET is_demo = TRUE
                    """
                ),
                {"id": demo_user_id},
            )
        from ..core.demo_users import mark_demo
        mark_demo(demo_user_id)
    except Exception as e:
        log.warning("demo_session: is_demo row write failed for %s: %s", demo_user_id, e)

    # Seed demo portfolio
    from ..engines.demo_seeder import seed_demo_portfolio

    seed_result = seed_demo_portfolio(demo_user_id)
    log.info("Demo seed result for %s: %s", demo_user_id, seed_result)
    if not seed_result.get("ok"):
        log.error("demo_session: portfolio seed failed for %s", demo_user_id)
        raise HTTPException(
            status_code=503,
            detail="The sample portfolio is temporarily unavailable. Please try again.",
        )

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


# ---------------------------------------------------------------------------
# Per-user API keys (MCP / CLI — a Pro perk). JWT-only + Pro-gated: you manage
# keys from the logged-in web app, you don't mint keys with a key. The key
# itself only works while the owner is Pro (re-checked live on tool calls).
# ---------------------------------------------------------------------------
def _require_pro(user_id: str) -> None:
    from ..core.config import settings as _s
    from ..engines.billing import is_plan_at_least
    if _s.PLAN_GATING_ENABLED and not is_plan_at_least(user_id, "pro"):
        raise HTTPException(status_code=403, detail={"detail": "upgrade_required", "required_tier": "pro"})


class CreateApiKeyReq(BaseModel):
    name: str | None = None


@router.post("/auth/api-keys", dependencies=[Depends(rate_limit("10/hour"))])
def create_api_key(body: CreateApiKeyReq, user_id: str = Depends(get_current_user_id)):
    """Mint a personal API key (Pro). The plaintext is returned ONCE."""
    _require_pro(user_id)
    from ..engines import api_key_engine
    res = api_key_engine.create_key(user_id, name=body.name)
    if not res.get("ok"):
        code = 400 if res.get("error") == "key_limit_reached" else 500
        raise HTTPException(status_code=code, detail=res.get("error") or "key_create_failed")
    return res


@router.get("/auth/api-keys", dependencies=[Depends(rate_limit("30/minute"))])
def list_api_keys(user_id: str = Depends(get_current_user_id)):
    """List the user's API keys (masked — no plaintext/hashes)."""
    _require_pro(user_id)
    from ..engines import api_key_engine
    return api_key_engine.list_keys(user_id)


@router.delete("/auth/api-keys/{key_id}", dependencies=[Depends(rate_limit("30/minute"))])
def revoke_api_key(key_id: str, user_id: str = Depends(get_current_user_id)):
    """Revoke one of the user's API keys."""
    _require_pro(user_id)
    from ..engines import api_key_engine
    return api_key_engine.revoke_key(user_id, key_id)
