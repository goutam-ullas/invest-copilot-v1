# app/engines/tool_api_usage.py
"""Telemetry + metering for the programmatic tools API (`/engines/tools/*`).

Two jobs, one rollup table:

  RECORD  — every programmatic tool call upserts into a per-(user, day, tool)
            row. This is the only usage signal the API/MCP channel has; without
            it we cannot tell whether external developers actually adopt it.
  METER   — `check_quota` reads today's total for a user so a free/dev tier can
            be capped without touching Pro (Pro is uncapped by default).

Both are OFF by default (`TOOL_API_TELEMETRY_ENABLED=0`, `TOOL_API_DEV_TIER_ENABLED=0`)
so enabling them is a deliberate operational decision, and the tools API behaves
exactly as it does today until they are turned on.

Engine contract: every entry point returns a dict and never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

TELEMETRY_ENABLED = os.getenv("TOOL_API_TELEMETRY_ENABLED", "0").lower() in ("1", "true", "yes")
DEV_TIER_ENABLED = os.getenv("TOOL_API_DEV_TIER_ENABLED", "0").lower() in ("1", "true", "yes")
# Daily call ceiling for a non-Pro ("dev") caller. Pro is uncapped unless a
# positive PRO limit is set (abuse backstop, not a product limit).
DEV_DAILY_LIMIT = int(os.getenv("TOOL_API_DEV_DAILY_LIMIT", "50"))
PRO_DAILY_LIMIT = int(os.getenv("TOOL_API_PRO_DAILY_LIMIT", "0"))  # 0 = unlimited


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_call(
    user_id: str,
    tool: str,
    *,
    ok: bool = True,
    duration_ms: int = 0,
    auth_mode: str = "unknown",
) -> dict:
    """Upsert one tool call into today's rollup. No-op when telemetry is off."""
    if not TELEMETRY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "telemetry_disabled"}
    if not user_id or not tool:
        return {"ok": False, "error": "missing_user_or_tool"}
    day = _today()
    err = 0 if ok else 1
    dur = max(0, int(duration_ms or 0))
    try:
        eng = get_engine()
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO tool_api_usage
                  (user_id, usage_date, tool, auth_mode, call_count, error_count,
                   duration_ms_total, last_called_at)
                VALUES (:u, :d, :t, :a, 1, :e, :ms, :now)
                ON CONFLICT (user_id, usage_date, tool) DO UPDATE SET
                  call_count        = tool_api_usage.call_count + 1,
                  error_count       = tool_api_usage.error_count + :e,
                  duration_ms_total = tool_api_usage.duration_ms_total + :ms,
                  auth_mode         = :a,
                  last_called_at    = :now
            """), {"u": user_id, "d": day, "t": tool[:64], "a": auth_mode[:16],
                   "e": err, "ms": dur, "now": _now()})
        return {"ok": True, "date": day, "tool": tool}
    except Exception as e:
        # Telemetry must never break a tool call.
        log.warning("record_call(%s, %s) failed: %s", user_id, tool, e)
        return {"ok": False, "error": str(e)}


def day_count(user_id: str, day: str | None = None) -> int:
    """Total programmatic tool calls by this user on `day` (default today)."""
    if not user_id:
        return 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT COALESCE(SUM(call_count), 0) FROM tool_api_usage "
                "WHERE user_id = :u AND usage_date = :d"
            ), {"u": user_id, "d": day or _today()}).scalar()
        return int(n or 0)
    except Exception as e:
        log.warning("day_count(%s) failed: %s", user_id, e)
        return 0


def check_quota(user_id: str, *, is_pro: bool) -> dict:
    """Is this caller allowed another tool call today?

    Returns {allowed, count, limit, tier}. `limit` of 0 means unlimited. Fails
    OPEN (allowed) on any error — metering must not take the API down.
    """
    tier = "pro" if is_pro else "dev"
    limit = PRO_DAILY_LIMIT if is_pro else DEV_DAILY_LIMIT
    if limit <= 0:
        return {"allowed": True, "count": 0, "limit": 0, "tier": tier}
    used = day_count(user_id)
    return {"allowed": used < limit, "count": used, "limit": limit, "tier": tier}


def usage_summary(user_id: str, days: int = 30) -> dict:
    """Per-caller usage rollup for the last `days` days: totals, by tool, by day."""
    if not user_id:
        return {"ok": False, "error": "no_user_id"}
    days = max(1, min(int(days or 30), 365))
    since = (datetime.now(timezone.utc).date() - timedelta(days=days - 1)).isoformat()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT usage_date, tool, call_count, error_count, duration_ms_total
                FROM tool_api_usage
                WHERE user_id = :u AND usage_date >= :s
                ORDER BY usage_date DESC
            """), {"u": user_id, "s": since}).fetchall()
    except Exception as e:
        log.warning("usage_summary(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}

    by_tool: dict[str, dict] = {}
    by_day: dict[str, int] = {}
    total = errors = duration = 0
    for r in rows:
        d = dict(r._mapping)
        calls = int(d.get("call_count") or 0)
        errs = int(d.get("error_count") or 0)
        ms = int(d.get("duration_ms_total") or 0)
        total += calls
        errors += errs
        duration += ms
        t = by_tool.setdefault(d["tool"], {"tool": d["tool"], "calls": 0, "errors": 0, "duration_ms_total": 0})
        t["calls"] += calls
        t["errors"] += errs
        t["duration_ms_total"] += ms
        by_day[d["usage_date"]] = by_day.get(d["usage_date"], 0) + calls

    return {
        "ok": True,
        "window_days": days,
        "since": since,
        "total_calls": total,
        "total_errors": errors,
        "avg_duration_ms": round(duration / total, 1) if total else None,
        "active_days": len(by_day),
        "by_tool": sorted(by_tool.values(), key=lambda x: -x["calls"]),
        "by_day": [{"date": k, "calls": v} for k, v in sorted(by_day.items(), reverse=True)],
        "telemetry_enabled": TELEMETRY_ENABLED,
    }


def platform_summary(days: int = 30, top_n: int = 25) -> dict:
    """Cross-user adoption rollup — the D1 retention read (callers, tools, volume)."""
    days = max(1, min(int(days or 30), 365))
    since = (datetime.now(timezone.utc).date() - timedelta(days=days - 1)).isoformat()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            tools = conn.execute(text("""
                SELECT tool,
                       SUM(call_count) AS calls,
                       SUM(error_count) AS errors,
                       COUNT(DISTINCT user_id) AS callers
                FROM tool_api_usage
                WHERE usage_date >= :s
                GROUP BY tool
                ORDER BY calls DESC
            """), {"s": since}).fetchall()
            totals = conn.execute(text("""
                SELECT COALESCE(SUM(call_count), 0) AS calls,
                       COUNT(DISTINCT user_id) AS callers,
                       COUNT(DISTINCT usage_date) AS days
                FROM tool_api_usage WHERE usage_date >= :s
            """), {"s": since}).fetchone()
    except Exception as e:
        log.warning("platform_summary failed: %s", e)
        return {"ok": False, "error": str(e)}

    t = dict(totals._mapping) if totals else {}
    return {
        "ok": True,
        "window_days": days,
        "since": since,
        "total_calls": int(t.get("calls") or 0),
        "unique_callers": int(t.get("callers") or 0),
        "active_days": int(t.get("days") or 0),
        "top_tools": [dict(r._mapping) for r in tools[:max(1, int(top_n or 25))]],
    }
