# app/engines/usage_tracker.py
"""
Daily usage tracking for Starter-tier rate limits.

Tracks per-user daily counts for chat messages and research lookups.
Pro-tier users bypass all limits. Counts reset automatically each day
(keyed by date string in user_daily_usage table).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

# Feature → (column_name, config_attr_for_limit)
_FEATURE_MAP = {
    "chat": ("chat_count", "STARTER_CHAT_LIMIT_PER_DAY"),
    "research": ("research_count", "STARTER_RESEARCH_LIMIT_PER_DAY"),
}


def get_usage(user_id: str) -> dict:
    """
    Return today's usage counts for a user.
    Returns {"chat_count": int, "research_count": int, "date": str}.
    Never raises.
    """
    today = _today_str()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT chat_count, research_count
                    FROM user_daily_usage
                    WHERE user_id = :uid AND usage_date = :d
                """),
                {"uid": user_id, "d": today},
            ).fetchone()
        if row:
            d = dict(row._mapping)
            return {"chat_count": d["chat_count"], "research_count": d["research_count"], "date": today}
        return {"chat_count": 0, "research_count": 0, "date": today}
    except Exception as e:
        log.warning("get_usage(%s) failed: %s", user_id, e)
        return {"chat_count": 0, "research_count": 0, "date": today}


def increment(user_id: str, feature: str) -> dict:
    """
    Increment a usage counter for today. Returns updated count.
    feature: "chat" or "research"
    Returns {"ok": bool, "count": int, "limit": int, "exceeded": bool}.
    Never raises.
    """
    if feature not in _FEATURE_MAP:
        return {"ok": False, "error": f"unknown feature: {feature}"}

    col, limit_attr = _FEATURE_MAP[feature]
    limit = getattr(settings, limit_attr, 999)
    today = _today_str()

    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

        with eng.connect() as conn:
            if is_sqlite:
                conn.execute(text(f"""
                    INSERT INTO user_daily_usage (user_id, usage_date, {col}, updated_at)
                    VALUES (:uid, :d, 1, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, usage_date) DO UPDATE
                      SET {col} = user_daily_usage.{col} + 1,
                          updated_at = CURRENT_TIMESTAMP
                """), {"uid": user_id, "d": today})
            else:
                conn.execute(text(f"""
                    INSERT INTO user_daily_usage (user_id, usage_date, {col}, updated_at)
                    VALUES (:uid, :d, 1, now())
                    ON CONFLICT(user_id, usage_date) DO UPDATE
                      SET {col} = user_daily_usage.{col} + 1,
                          updated_at = now()
                """), {"uid": user_id, "d": today})
            conn.commit()

            row = conn.execute(
                text(f"SELECT {col} FROM user_daily_usage WHERE user_id = :uid AND usage_date = :d"),
                {"uid": user_id, "d": today},
            ).fetchone()
            count = dict(row._mapping)[col] if row else 1

        return {"ok": True, "count": count, "limit": limit, "exceeded": count > limit}
    except Exception as e:
        log.warning("increment(%s, %s) failed: %s", user_id, feature, e)
        return {"ok": True, "count": 0, "limit": limit, "exceeded": False}


def check_limit(user_id: str, feature: str) -> dict:
    """
    Check if a Starter user has exceeded their daily limit for a feature.
    Returns {"allowed": bool, "used": int, "limit": int}.
    Pro users always get {"allowed": True}.
    Never raises.
    """
    if feature not in _FEATURE_MAP:
        return {"allowed": True, "used": 0, "limit": 999}

    # Pricing v2 charges for the breadth of the kept record, not for how often
    # you use the product. A daily cap on research throttles the exact act the
    # north star counts, and punishes the engaged user hardest while leaving
    # the idle one untouched — so under v2 there is no daily cap at all.
    # Capacity is enforced where a conviction is authored, not here.
    try:
        from .entitlements import pricing_v2_enabled
        if pricing_v2_enabled():
            return {"allowed": True, "used": 0, "limit": -1, "model": "v2_breadth"}
    except Exception:
        pass  # fall through to the daily model

    # Pro users bypass all limits. Demo sessions read as Pro here too — see
    # the demo branch in `billing.get_user_plan` (2026-07-30).
    try:
        from .billing import is_plan_at_least
        if is_plan_at_least(user_id, "pro"):
            return {"allowed": True, "used": 0, "limit": -1}  # -1 = unlimited
    except Exception:
        pass  # If billing check fails, apply limits conservatively

    col, limit_attr = _FEATURE_MAP[feature]
    limit = getattr(settings, limit_attr, 999)

    usage = get_usage(user_id)
    used = usage.get(f"{feature}_count", 0)
    return {"allowed": used < limit, "used": used, "limit": limit}


def _today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")
