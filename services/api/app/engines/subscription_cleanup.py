"""Prune `user_subscriptions` rows whose user_id no longer exists in
Supabase auth.users.

Background — 2026-05-17. The pre-fix demo-session flow called
`create_trial(demo_user_id, tier="pro")` on every "Try demo" click,
which wrote a row in `user_subscriptions` for the ephemeral demo UUID.
The UUIDs were never persisted to Supabase auth.users, but the
subscription rows accumulated indefinitely (~220+ orphans by the
time we caught it).

Subsequent commits stopped the bleed (demo sessions no longer write
subscriptions; plan gating reads the `is_demo` JWT claim instead).
This engine cleans up the historical accumulation and runs nightly
to catch any other path that might leak orphan rows.

Logic: page through Supabase admin `/auth/v1/admin/users`, build the
set of real user_ids, then DELETE any `user_subscriptions.user_id`
not in that set. Idempotent. Safe to run multiple times.

Never raises — returns a result dict like the rest of the engines.
"""
from __future__ import annotations

import logging
from typing import Iterable

import httpx
from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine

log = logging.getLogger(__name__)


def _fetch_real_supabase_uids() -> set[str]:
    """Page through Supabase admin /users until exhausted. Returns the
    set of all real user_ids. Raises on auth/network errors so the
    caller can decide whether to skip the destructive DELETE step."""
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        raise RuntimeError("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY not configured")

    real: set[str] = set()
    page = 1
    headers = {
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
    }
    while True:
        resp = httpx.get(
            f"{settings.SUPABASE_URL}/auth/v1/admin/users",
            headers=headers,
            params={"page": page, "per_page": 200},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        users = data.get("users") if isinstance(data, dict) else data
        if not users:
            break
        for u in users:
            uid = u.get("id")
            if uid:
                real.add(str(uid))
        if len(users) < 200:
            break
        page += 1
    return real


def prune_orphan_user_subscriptions(dry_run: bool = False) -> dict:
    """Delete rows in user_subscriptions whose user_id is not in
    Supabase auth.users. Returns a count summary.

    Safety:
      - Aborts if the real-user list looks suspiciously small (< 3)
        to avoid wiping the table if the admin API hiccups.
      - dry_run mode reports counts without DELETE.
    """
    try:
        real = _fetch_real_supabase_uids()
    except Exception as e:
        log.warning("subscription_cleanup: Supabase admin fetch failed: %s", e)
        return {"ok": False, "error": f"supabase_fetch_failed: {e}"}

    if len(real) < 3:
        log.warning("subscription_cleanup: only %d real users — refusing to prune", len(real))
        return {"ok": False, "error": f"too_few_real_users:{len(real)}", "real_count": len(real)}

    eng = get_engine()
    with eng.connect() as conn:
        all_uids = [str(r[0]) for r in conn.execute(text("SELECT user_id FROM user_subscriptions")).all()]

    orphans = [uid for uid in all_uids if uid not in real]
    log.info("subscription_cleanup: %d real users, %d subscription rows, %d orphans",
             len(real), len(all_uids), len(orphans))

    if dry_run or not orphans:
        return {
            "ok": True,
            "real_count": len(real),
            "subscription_count": len(all_uids),
            "orphan_count": len(orphans),
            "deleted": 0 if dry_run else len(orphans),
            "dry_run": dry_run,
        }

    try:
        with eng.begin() as conn:
            # Batched delete to avoid one massive parameter list
            for i in range(0, len(orphans), 100):
                batch = orphans[i:i + 100]
                conn.execute(
                    text("DELETE FROM user_subscriptions WHERE user_id = ANY(:uids)"),
                    {"uids": batch},
                )
    except Exception as e:
        log.exception("subscription_cleanup: DELETE failed: %s", e)
        return {"ok": False, "error": str(e), "orphan_count": len(orphans)}

    log.info("subscription_cleanup: deleted %d orphan rows", len(orphans))
    return {
        "ok": True,
        "real_count": len(real),
        "subscription_count": len(all_uids),
        "orphan_count": len(orphans),
        "deleted": len(orphans),
    }


def run_subscription_cleanup() -> dict:
    """Scheduler entry point. Always returns {ok: bool}."""
    return prune_orphan_user_subscriptions(dry_run=False)
