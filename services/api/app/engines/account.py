# app/engines/account.py
"""
Account management engine — handles permanent account deletion.

Deletes all user data from the database, cancels Stripe subscription,
removes SnapTrade registration, and deletes the Supabase auth user.

All operations are best-effort: if one cleanup step fails, the others
still proceed. Returns {"ok": True, "tables_cleaned": N} on success.
"""
from __future__ import annotations

import logging

import httpx
from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

# Tables with user_id column to clean up on account deletion.
# NOTE: when adding new user-scoped tables, append here.
_USER_TABLES = [
    "portfolio_positions",
    "portfolio_lots",
    "portfolio_accounts",
    "broker_connections",
    "snaptrade_user_secrets",
    "user_subscriptions",
    "user_daily_usage",
    "symbol_lifecycle",
    "coverage_universe",
    "thesis_versions",
    "user_screener_rankings",
    "investment_goals",
    "user_preferences",
    "app_users",  # uses 'id' not 'user_id'
]


def delete_user_account(user_id: str) -> dict:
    """
    Permanently delete a user account and all associated data.

    Steps:
    1. Cancel Stripe subscription immediately (if active)
    2. Delete SnapTrade user (if registered)
    3. Delete user rows from all user-scoped tables
    4. Delete Supabase auth user via Admin API

    Returns {"ok": True, "tables_cleaned": N}. Never raises.
    """
    errors: list[str] = []

    # 1. Cancel Stripe subscription immediately
    _cancel_stripe(user_id, errors)

    # 2. Delete SnapTrade user
    _delete_snaptrade_user(user_id, errors)

    # 3. Clean user data from all tables
    tables_cleaned = _purge_user_data(user_id, errors)

    # 4. Delete Supabase auth user
    _delete_supabase_user(user_id, errors)

    if errors:
        log.warning("delete_user_account(%s) completed with %d errors: %s", user_id, len(errors), errors)

    return {
        "ok": True,
        "tables_cleaned": tables_cleaned,
        "errors": errors if errors else None,
    }


def _cancel_stripe(user_id: str, errors: list[str]) -> None:
    """Cancel Stripe subscription immediately (not at period end)."""
    try:
        if not settings.STRIPE_SECRET_KEY:
            return

        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT stripe_subscription_id FROM user_subscriptions WHERE user_id = :uid"),
                {"uid": user_id},
            ).fetchone()

        if not row:
            return

        sub_id = row[0]
        if not sub_id:
            return

        import stripe  # type: ignore
        stripe.api_key = settings.STRIPE_SECRET_KEY
        stripe.Subscription.cancel(sub_id)
        log.info("Stripe subscription %s cancelled for deleted user %s", sub_id, user_id)
    except Exception as e:
        log.warning("Failed to cancel Stripe for user %s: %s", user_id, e)
        errors.append(f"stripe: {e}")


def _delete_snaptrade_user(user_id: str, errors: list[str]) -> None:
    """Delete SnapTrade registration if exists."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT snaptrade_user_id, user_secret_enc FROM snaptrade_user_secrets WHERE user_id = :uid"),
                {"uid": user_id},
            ).fetchone()

        if not row:
            return

        snap_user_id, secret_enc = row[0], row[1]
        if not snap_user_id:
            return

        from ..integrations.broker_crypto import decrypt_token
        from ..integrations.snaptrade.client import delete_user

        user_secret = decrypt_token(secret_enc)
        delete_user(snap_user_id, user_secret)
        log.info("SnapTrade user %s deleted for user %s", snap_user_id, user_id)
    except Exception as e:
        log.warning("Failed to delete SnapTrade user for %s: %s", user_id, e)
        errors.append(f"snaptrade: {e}")


def _purge_user_data(user_id: str, errors: list[str]) -> int:
    """Delete all user rows from known tables. Returns count of tables cleaned."""
    cleaned = 0
    eng = get_engine()
    with eng.connect() as conn:
        for table in _USER_TABLES:
            try:
                # app_users uses 'id' as the user column
                col = "id" if table == "app_users" else "user_id"
                conn.execute(
                    text(f"DELETE FROM {table} WHERE {col} = :uid"),
                    {"uid": user_id},
                )
                cleaned += 1
            except Exception as e:
                # Table may not exist in some environments
                log.debug("Skipping table %s cleanup for user %s: %s", table, user_id, e)
        conn.commit()
    return cleaned


def _delete_supabase_user(user_id: str, errors: list[str]) -> None:
    """Delete the user from Supabase Auth via the Admin API."""
    try:
        if not settings.SUPABASE_SERVICE_ROLE_KEY or not settings.SUPABASE_URL:
            log.warning("SUPABASE_SERVICE_ROLE_KEY or SUPABASE_URL not set — skipping auth user deletion")
            return

        url = f"{settings.SUPABASE_URL}/auth/v1/admin/users/{user_id}"
        resp = httpx.delete(
            url,
            headers={
                "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
                "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
            },
            timeout=10,
        )
        if resp.status_code in (200, 204):
            log.info("Supabase auth user %s deleted", user_id)
        else:
            log.warning("Supabase user deletion returned %d: %s", resp.status_code, resp.text[:200])
            errors.append(f"supabase: HTTP {resp.status_code}")
    except Exception as e:
        log.warning("Failed to delete Supabase user %s: %s", user_id, e)
        errors.append(f"supabase: {e}")
