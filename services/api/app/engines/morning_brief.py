"""Morning Brief — daily AI-authored portfolio intelligence brief.

Assembles 5 sections from existing data: portfolio recap, thesis health
dashboard, calendar, daily insight, and suggested action. One optional
Haiku call for narrative polish; everything else is deterministic.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta
from functools import lru_cache

from sqlalchemy import text

from ..db import get_engine
from .expectations import read_pref
from .thesis_health import compute_thesis_health

log = logging.getLogger(__name__)

MORNING_BRIEF_ENABLED = os.getenv("MORNING_BRIEF_ENABLED", "1").lower() in ("1", "true", "yes")
# Portfolio facts are a daily snapshot. The UTC date is already part of the
# cache key; a one-day TTL prevents needless intraday rebuilds while still
# guaranteeing a fresh snapshot after the date rolls over. Portfolio writes
# explicitly invalidate this cache below.
MORNING_BRIEF_CACHE_TTL = int(os.getenv("MORNING_BRIEF_CACHE_TTL", "86400"))
# 2026-06-14 — trust-based engagement: the brief streak is gamification
# (rewards daily opens, which behavioral-finance evidence says harms
# investors). Off by default; the table is left intact (additive rule).
MORNING_BRIEF_STREAKS_ENABLED = os.getenv("MORNING_BRIEF_STREAKS_ENABLED", "0").lower() in ("1", "true", "yes")
# No-holdings users get a MARKET-ONLY Today (the market read + Dawo's market note
# + ideas the frontend already fetches) instead of an empty state. Default off —
# ship dark, dogfood, then flip.
BRIEF_MARKET_ONLY_ENABLED = os.getenv("BRIEF_MARKET_ONLY_ENABLED", "0").lower() in ("1", "true", "yes")
_ZERO_STREAK = {"current": 0, "longest": 0, "last_read_date": None, "frost_available": False}

# In-process brief cache: {(user_id, date_str): (brief_dict, timestamp)}
_brief_cache: dict[tuple[str, str], tuple[dict, float]] = {}


def _cache_get(user_id: str) -> dict | None:
    key = (user_id, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    entry = _brief_cache.get(key)
    if entry is None:
        return None
    brief, ts = entry
    import time
    if time.time() - ts > MORNING_BRIEF_CACHE_TTL:
        _brief_cache.pop(key, None)
        return None
    return brief


def _cache_set(user_id: str, brief: dict) -> None:
    import time
    key = (user_id, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    _brief_cache[key] = (brief, time.time())


def invalidate_morning_brief(user_id: str) -> None:
    """Drop every in-process fact snapshot for a user after portfolio changes."""
    if not user_id:
        return
    for key in [k for k in _brief_cache if k[0] == user_id]:
        _brief_cache.pop(key, None)


def _json_loads_safe(val):
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Section 1: Portfolio Overnight Recap
# ---------------------------------------------------------------------------

def _build_portfolio_recap(conn, user_id: str) -> dict:
    """Portfolio value, day change, WTD change, top movers, SPY comparison, market context."""
    from .market_calendar import get_market_status, previous_week_last_close_date
    from datetime import date as _date

    market_ctx = get_market_status()
    wtd_baseline_date = previous_week_last_close_date(
        _date.fromisoformat(market_ctx["last_trading_date"])
    )

    positions = conn.execute(text(
        "SELECT symbol, qty, avg_cost, mkt_price "
        "FROM portfolio_positions "
        "WHERE (user_id = :uid OR user_id IS NULL) AND COALESCE(qty, 0) <> 0"
    ), {"uid": user_id}).fetchall()

    if not positions:
        return {"total_value": 0, "day_change": 0, "day_change_pct": 0,
                "wtd_change": None, "wtd_change_pct": None,
                "spy_change_pct": 0, "spy_wtd_change_pct": None,
                "top_movers": [], "position_count": 0,
                "market_context": market_ctx}

    holdings = []

    for row in positions:
        sym = str(row[0]).upper()
        qty = float(row[1] or 0)
        holdings.append({"symbol": sym, "qty": qty})

    movers = []
    total_day_change = 0.0
    total_prev_value = 0.0
    total_value = 0.0
    total_wtd_change = 0.0
    total_wtd_baseline_value = 0.0
    has_wtd = False
    for h in holdings:
        sym = h["symbol"]
        try:
            rows = conn.execute(text(
                "SELECT ts, close FROM market_price_daily "
                "WHERE symbol = :sym ORDER BY ts DESC LIMIT 6"
            ), {"sym": sym}).fetchall()
            if len(rows) >= 2:
                today_close = float(rows[0][1])
                prev_close = float(rows[1][1])
                change_pct = ((today_close - prev_close) / prev_close * 100) if prev_close else 0
                day_change_val = (today_close - prev_close) * h["qty"]
                total_day_change += day_change_val
                total_prev_value += prev_close * h["qty"]
                total_value += today_close * h["qty"]

                # WTD: find the row matching wtd_baseline_date
                wtd_baseline_close = None
                for r in rows:
                    row_date = str(r[0])[:10]
                    if row_date == wtd_baseline_date.isoformat():
                        wtd_baseline_close = float(r[1])
                        break
                # Fallback: use the oldest row if it predates this week
                if wtd_baseline_close is None and len(rows) >= 3:
                    oldest_date = str(rows[-1][0])[:10]
                    if oldest_date <= wtd_baseline_date.isoformat():
                        wtd_baseline_close = float(rows[-1][1])

                wtd_pct = None
                if wtd_baseline_close and wtd_baseline_close > 0:
                    wtd_pct = round((today_close - wtd_baseline_close) / wtd_baseline_close * 100, 2)
                    total_wtd_change += (today_close - wtd_baseline_close) * h["qty"]
                    total_wtd_baseline_value += wtd_baseline_close * h["qty"]
                    has_wtd = True

                movers.append({
                    "symbol": sym,
                    "change_pct": round(change_pct, 2),
                    "change_value": round(day_change_val, 2),
                    "wtd_change_pct": wtd_pct,
                })
            elif len(rows) == 1:
                total_value += float(rows[0][1]) * h["qty"]
                total_prev_value += float(rows[0][1]) * h["qty"]
        except Exception:
            pass

    # Sort by absolute change for top movers
    movers.sort(key=lambda m: abs(m["change_pct"]), reverse=True)
    top_movers = movers[:5]

    # SPY comparison (day + WTD)
    spy_change = 0.0
    spy_wtd_change = None
    try:
        spy_rows = conn.execute(text(
            "SELECT ts, close FROM market_price_daily "
            "WHERE symbol = 'SPY' ORDER BY ts DESC LIMIT 6"
        )).fetchall()
        if len(spy_rows) >= 2:
            spy_change = round(
                (float(spy_rows[0][1]) - float(spy_rows[1][1])) / float(spy_rows[1][1]) * 100, 2
            )
            # SPY WTD
            for r in spy_rows:
                if str(r[0])[:10] == wtd_baseline_date.isoformat():
                    baseline = float(r[1])
                    if baseline > 0:
                        spy_wtd_change = round(
                            (float(spy_rows[0][1]) - baseline) / baseline * 100, 2
                        )
                    break
    except Exception:
        pass

    day_change_pct = round((total_day_change / total_prev_value * 100) if total_prev_value else 0, 2)
    wtd_change_pct = round((total_wtd_change / total_wtd_baseline_value * 100) if total_wtd_baseline_value else 0, 2) if has_wtd else None

    return {
        "total_value": round(total_value, 2),
        "day_change": round(total_day_change, 2),
        "day_change_pct": day_change_pct,
        "wtd_change": round(total_wtd_change, 2) if has_wtd else None,
        "wtd_change_pct": wtd_change_pct,
        "spy_change_pct": spy_change,
        "spy_wtd_change_pct": spy_wtd_change,
        "top_movers": top_movers,
        "position_count": len(holdings),
        "market_context": market_ctx,
    }


# ---------------------------------------------------------------------------
# Section 3: Today's Calendar
# ---------------------------------------------------------------------------

def _build_calendar(conn, symbols: list[str]) -> list[dict]:
    """Earnings and catalyst events for held/watched symbols."""
    events = []
    if not symbols:
        return events

    now = datetime.now(timezone.utc)
    week_end = now + timedelta(days=7)

    # Earnings calendar — deduplicate by symbol, keeping the most
    # recently updated row (Finnhub often shifts the report_date as
    # the actual date approaches, creating near-duplicate rows).
    try:
        with conn.begin_nested():
            placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
            params = {f"s{i}": s for i, s in enumerate(symbols)}
            params["start"] = now.strftime("%Y-%m-%d")
            params["end"] = week_end.strftime("%Y-%m-%d")
            rows = conn.execute(text(
                f"SELECT symbol, report_date, updated_at FROM earnings_calendar "
                f"WHERE symbol IN ({placeholders}) "
                f"AND report_date >= :start AND report_date <= :end "
                f"ORDER BY updated_at DESC LIMIT 50"
            ), params).fetchall()
            seen_earnings: set[str] = set()
            for r in rows:
                sym = str(r[0])
                if sym in seen_earnings:
                    continue
                seen_earnings.add(sym)
                events.append({
                    "symbol": sym,
                    "event_type": "earnings",
                    "date": str(r[1]),
                    "detail": f"{sym} earnings report",
                })
    except Exception:
        pass

    # Catalyst windows from analyst_research
    try:
        with conn.begin_nested():
            placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
            params = {f"s{i}": s for i, s in enumerate(symbols)}
            rows = conn.execute(text(
                f"SELECT symbol, checklist_json FROM analyst_research "
                f"WHERE symbol IN ({placeholders}) AND {read_pref.mv_filter()} "
                f"ORDER BY {read_pref.mv_prefer_order()}run_ts DESC"
            ), params).fetchall()
            seen = set()
            for r in rows:
                sym = str(r[0])
                if sym in seen:
                    continue
                seen.add(sym)
                cj = _json_loads_safe(r[1]) or {}
                ttc = cj.get("time_to_catalyst_days")
                if ttc and int(ttc) <= 30:
                    events.append({
                        "symbol": sym,
                        "event_type": "catalyst",
                        "date": (now + timedelta(days=int(ttc))).strftime("%Y-%m-%d"),
                        "detail": f"{sym} catalyst window ~{ttc} days",
                    })
    except Exception:
        pass

    events.sort(key=lambda e: e["date"])
    return events[:10]


# ---------------------------------------------------------------------------
# Section 4: Daily Insight (rotating pool, deterministic by day-of-year)
# ---------------------------------------------------------------------------

def _build_daily_insight(conn, user_id: str, symbols: list[str]) -> dict:
    """Pick one non-obvious insight from a rotating pool."""
    day_index = datetime.now(timezone.utc).timetuple().tm_yday % 7
    insight = {"headline": "", "detail": "", "category": "general", "data": {}}

    try:
        with conn.begin_nested():
            if day_index == 0:
                insight = _insight_insider_activity(conn, symbols)
            elif day_index == 1:
                insight = _insight_sector_concentration(conn, user_id)
            elif day_index == 2:
                insight = _insight_forensic_flags(conn, symbols)
            elif day_index == 3:
                insight = _insight_estimate_momentum(conn, symbols)
            elif day_index == 4:
                insight = _insight_conviction_spread(conn, symbols)
            elif day_index == 5:
                insight = _insight_earnings_track_record(conn, symbols)
            else:
                insight = _insight_price_momentum(conn, symbols)
    except Exception as e:
        log.warning("daily insight generation failed: %s", e)

    if not insight.get("headline"):
        insight = {
            "headline": "Your portfolio is being monitored",
            "detail": "All signals are within normal ranges today.",
            "category": "general",
            "data": {},
        }
    return insight


def _insight_insider_activity(conn, symbols: list[str]) -> dict:
    if not symbols:
        return {}
    placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
    params = {f"s{i}": s for i, s in enumerate(symbols)}
    rows = conn.execute(text(
        f"SELECT symbol, net_buy_90d_usd, exec_buy_count FROM insider_signals "
        f"WHERE symbol IN ({placeholders}) AND net_buy_90d_usd > 0 "
        f"ORDER BY net_buy_90d_usd DESC LIMIT 5"
    ), params).fetchall()
    if not rows:
        return {}
    count = len(rows)
    top = str(rows[0][0])
    return {
        "headline": f"Insider buying detected at {count} of your holdings",
        "detail": f"{top} leads with ${float(rows[0][1]):,.0f} in net insider purchases over 90 days.",
        "category": "insider",
        "data": {"symbols": [str(r[0]) for r in rows], "count": count},
    }


def _insight_sector_concentration(conn, user_id: str) -> dict:
    rows = conn.execute(text(
        "SELECT pp.symbol, cp.sector "
        "FROM portfolio_positions pp "
        "LEFT JOIN company_profiles cp ON pp.symbol = cp.symbol "
        "WHERE (pp.user_id = :uid OR pp.user_id IS NULL) AND COALESCE(pp.qty, 0) > 0"
    ), {"uid": user_id}).fetchall()
    if not rows:
        return {}
    sectors: dict[str, int] = {}
    for r in rows:
        sec = str(r[1] or "Unknown")
        sectors[sec] = sectors.get(sec, 0) + 1
    total = sum(sectors.values())
    top_sector = max(sectors, key=sectors.get)  # type: ignore[arg-type]
    pct = round(sectors[top_sector] / total * 100)
    if pct < 30:
        return {
            "headline": "Your portfolio is well-diversified across sectors",
            "detail": f"No single sector exceeds 30% — {top_sector} is your largest at {pct}%.",
            "category": "concentration",
            "data": {"top_sector": top_sector, "pct": pct},
        }
    return {
        "headline": f"{top_sector} is {pct}% of your portfolio",
        "detail": f"High concentration in one sector increases risk if that sector underperforms.",
        "category": "concentration",
        "data": {"top_sector": top_sector, "pct": pct},
    }


def _insight_forensic_flags(conn, symbols: list[str]) -> dict:
    if not symbols:
        return {}
    placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
    params = {f"s{i}": s for i, s in enumerate(symbols)}
    rows = conn.execute(text(
        f"SELECT symbol, beneish_flag, piotroski_f FROM forensic_signals "
        f"WHERE symbol IN ({placeholders}) "
        f"ORDER BY run_ts DESC"
    ), params).fetchall()
    flagged = []
    seen = set()
    for r in rows:
        sym = str(r[0])
        if sym in seen:
            continue
        seen.add(sym)
        if r[1] and str(r[1]).lower() in ("flagged", "likely_manipulator"):
            flagged.append(sym)
        elif r[2] is not None and float(r[2]) <= 3:
            flagged.append(sym)
    if not flagged:
        return {
            "headline": "All holdings pass forensic quality checks",
            "detail": "No Beneish M-score flags or weak Piotroski F-scores detected.",
            "category": "forensic",
            "data": {},
        }
    return {
        "headline": f"Forensic quality flag at {len(flagged)} holding{'s' if len(flagged) > 1 else ''}",
        "detail": f"{', '.join(flagged[:3])} showed accounting quality concerns worth reviewing.",
        "category": "forensic",
        "data": {"flagged": flagged},
    }


def _insight_estimate_momentum(conn, symbols: list[str]) -> dict:
    if not symbols:
        return {}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
    params = {f"s{i}": s for i, s in enumerate(symbols)}
    params["cutoff"] = cutoff
    rows = conn.execute(text(
        f"SELECT symbol, direction FROM estimate_revisions "
        f"WHERE symbol IN ({placeholders}) AND revision_date >= :cutoff"
    ), params).fetchall()
    ups = sum(1 for r in rows if (r[1] or "").lower() == "up")
    downs = sum(1 for r in rows if (r[1] or "").lower() == "down")
    if not rows:
        return {}
    return {
        "headline": f"Estimate revisions this month: {ups} up, {downs} down",
        "detail": f"{'Positive' if ups > downs else 'Negative' if downs > ups else 'Mixed'} revision momentum across your holdings.",
        "category": "estimates",
        "data": {"ups": ups, "downs": downs, "total": len(rows)},
    }


def _insight_conviction_spread(conn, symbols: list[str]) -> dict:
    if not symbols:
        return {}
    placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
    params = {f"s{i}": s for i, s in enumerate(symbols)}
    rows = conn.execute(text(
        f"SELECT symbol, conviction FROM analyst_rankings "
        f"WHERE symbol IN ({placeholders}) AND conviction IS NOT NULL "
        f"ORDER BY run_ts DESC"
    ), params).fetchall()
    seen: dict[str, float] = {}
    for r in rows:
        sym = str(r[0])
        if sym not in seen:
            seen[sym] = float(r[1])
    if len(seen) < 2:
        return {}
    vals = list(seen.values())
    avg = sum(vals) / len(vals)
    high = max(seen, key=seen.get)  # type: ignore[arg-type]
    low = min(seen, key=seen.get)  # type: ignore[arg-type]
    return {
        "headline": f"Conviction spread: {high} ({seen[high]:.0f}) vs {low} ({seen[low]:.0f})",
        "detail": f"Average conviction across your holdings is {avg:.0f}. Consider reviewing low-conviction positions.",
        "category": "conviction",
        "data": {"high": high, "low": low, "avg": round(avg)},
    }


def _insight_earnings_track_record(conn, symbols: list[str]) -> dict:
    if not symbols:
        return {}
    placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
    params = {f"s{i}": s for i, s in enumerate(symbols)}
    rows = conn.execute(text(
        f"SELECT symbol, surprise_dir FROM earnings_actuals "
        f"WHERE symbol IN ({placeholders}) "
        f"ORDER BY reported_at DESC LIMIT 20"
    ), params).fetchall()
    if not rows:
        return {}
    beats = sum(1 for r in rows if (r[1] or "").lower() == "beat")
    misses = sum(1 for r in rows if (r[1] or "").lower() == "miss")
    return {
        "headline": f"Your holdings' earnings track: {beats} beats, {misses} misses (last 20)",
        "detail": f"{round(beats / len(rows) * 100)}% beat rate across recent quarters.",
        "category": "earnings",
        "data": {"beats": beats, "misses": misses, "total": len(rows)},
    }


def _insight_price_momentum(conn, symbols: list[str]) -> dict:
    if not symbols:
        return {}
    seen: dict[str, float] = {}
    cutoff_30d = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    for sym in symbols:
        rows = conn.execute(text(
            "SELECT close FROM market_price_daily "
            "WHERE symbol = :sym AND ts >= :cutoff "
            "ORDER BY ts ASC LIMIT 1"
        ), {"sym": sym, "cutoff": cutoff_30d}).fetchall()
        latest = conn.execute(text(
            "SELECT close FROM market_price_daily "
            "WHERE symbol = :sym ORDER BY ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if rows and latest and rows[0][0]:
            old_price = float(rows[0][0])
            new_price = float(latest[0])
            if old_price > 0:
                seen[sym] = round((new_price - old_price) / old_price * 100, 1)
    if not seen:
        return {}
    strong = [s for s, v in seen.items() if v > 5]
    weak = [s for s, v in seen.items() if v < -5]
    if strong:
        return {
            "headline": f"{len(strong)} holding{'s' if len(strong) > 1 else ''} showing strong momentum",
            "detail": f"{', '.join(strong[:3])} gained >5% this month.",
            "category": "momentum",
            "data": {"strong": strong, "weak": weak},
        }
    if weak:
        return {
            "headline": f"{len(weak)} holding{'s' if len(weak) > 1 else ''} in a downtrend",
            "detail": f"{', '.join(weak[:3])} lost >5% this month.",
            "category": "momentum",
            "data": {"strong": strong, "weak": weak},
        }
    return {
        "headline": "Momentum is neutral across your portfolio",
        "detail": "No strong directional trends this month.",
        "category": "momentum",
        "data": {},
    }


# ---------------------------------------------------------------------------
# Section 5: Suggested Action
# ---------------------------------------------------------------------------

def _build_suggested_action(thesis_dashboard: list[dict], calendar: list[dict],
                            top_movers: list[dict]) -> dict:
    """Pick the single highest-priority action."""
    # Priority 1: Threatened thesis
    threatened = [t for t in thesis_dashboard if t["status"] == "threatened"]
    if threatened:
        sym = threatened[0]["symbol"]
        return {
            "action_type": "review_thesis",
            "symbol": sym,
            "reason": f"{sym} thesis is under pressure — review your position",
            "target_screen": f"symbol/{sym}",
        }

    # Priority 2: Upcoming earnings for a held symbol
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d")
    earnings_soon = [e for e in calendar if e["event_type"] == "earnings"
                     and e["date"] <= tomorrow]
    if earnings_soon:
        sym = earnings_soon[0]["symbol"]
        return {
            "action_type": "earnings_prep",
            "symbol": sym,
            "reason": f"{sym} reports earnings soon — review expectations",
            "target_screen": f"symbol/{sym}",
        }

    # Priority 3: Watch-status thesis
    watching = [t for t in thesis_dashboard if t["status"] == "watch"]
    if watching:
        sym = watching[0]["symbol"]
        return {
            "action_type": "monitor_thesis",
            "symbol": sym,
            "reason": f"{sym} showing mixed signals — worth monitoring",
            "target_screen": f"symbol/{sym}",
        }

    # Priority 4: Big mover worth investigating
    if top_movers:
        biggest = top_movers[0]
        if abs(biggest["change_pct"]) >= 3:
            sym = biggest["symbol"]
            direction = "surged" if biggest["change_pct"] > 0 else "dropped"
            return {
                "action_type": "investigate_mover",
                "symbol": sym,
                "reason": f"{sym} {direction} {abs(biggest['change_pct']):.1f}% — investigate the move",
                "target_screen": f"symbol/{sym}",
            }

    return {
        "action_type": "explore",
        "symbol": None,
        "reason": "Explore new investment ideas matching your portfolio gaps",
        "target_screen": "opportunities",
    }


# ---------------------------------------------------------------------------
# Pulse computation
# ---------------------------------------------------------------------------

def _compute_pulse(thesis_dashboard: list[dict], day_change_pct: float,
                   calendar: list[dict]) -> str:
    """Portfolio mood: strong / steady / attention."""
    threatened_count = sum(1 for t in thesis_dashboard if t["status"] == "threatened")
    watch_count = sum(1 for t in thesis_dashboard if t["status"] == "watch")
    positive_count = sum(1 for t in thesis_dashboard
                         if t["status"] in ("on_track", "playing_out"))

    if threatened_count >= 2 or day_change_pct <= -3:
        return "attention"
    if threatened_count >= 1 or watch_count >= 3 or day_change_pct <= -1.5:
        return "steady"
    if positive_count >= len(thesis_dashboard) * 0.6 and day_change_pct >= -0.5:
        return "strong"
    return "steady"


# ---------------------------------------------------------------------------
# Streak management
# ---------------------------------------------------------------------------

def _get_streak(conn, user_id: str) -> dict:
    """Read current streak state."""
    try:
        with conn.begin_nested():
            row = conn.execute(text(
                "SELECT current_streak, longest_streak, last_read_date, frost_available "
                "FROM user_brief_streaks WHERE user_id = :uid"
            ), {"uid": user_id}).fetchone()
            if row:
                return {
                    "current": int(row[0]),
                    "longest": int(row[1]),
                    "last_read_date": str(row[2]) if row[2] else None,
                    "frost_available": bool(row[3]),
                }
    except Exception:
        pass
    return {"current": 0, "longest": 0, "last_read_date": None, "frost_available": True}


def record_brief_read(user_id: str) -> dict:
    """Mark today's brief as read and update streak. Returns updated streak."""
    if not user_id:
        return {"ok": False, "error": "no_user"}
    # Streaks are off by default (trust-based engagement) — no-op the
    # increment so opening the brief never feeds a daily-open habit loop.
    if not MORNING_BRIEF_STREAKS_ENABLED:
        return {"ok": True, "streak": dict(_ZERO_STREAK), "skipped": "streaks_disabled"}
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        weekday = now.weekday()  # 0=Mon, 5=Sat, 6=Sun

        with eng.connect() as conn:
            streak = _get_streak(conn, user_id)
            last_read = streak["last_read_date"]

            if last_read == today:
                return {"ok": True, "streak": streak, "already_read": True}

            current = streak["current"]
            frost = streak["frost_available"]

            if last_read:
                last_date = datetime.strptime(last_read, "%Y-%m-%d")
                days_gap = (now.date() - last_date.date()).days

                # Count weekdays in the gap
                weekday_gap = 0
                for i in range(1, days_gap):
                    d = last_date.date() + timedelta(days=i)
                    if d.weekday() < 5:  # Mon-Fri
                        weekday_gap += 1

                if weekday_gap == 0:
                    # Adjacent weekday or weekend — streak continues
                    current += 1
                elif weekday_gap == 1 and frost:
                    # One missed weekday — use frost
                    current += 1
                    frost = False
                else:
                    # Streak broken
                    current = 1
                    frost = True
            else:
                current = 1

            longest = max(streak["longest"], current)

            conn.execute(text("""
                INSERT INTO user_brief_streaks (user_id, current_streak, longest_streak,
                    last_read_date, frost_available, updated_at)
                VALUES (:uid, :current, :longest, :today, :frost, :now)
                ON CONFLICT (user_id) DO UPDATE SET
                    current_streak = :current,
                    longest_streak = :longest,
                    last_read_date = :today,
                    frost_available = :frost,
                    updated_at = :now
            """), {
                "uid": user_id, "current": current, "longest": longest,
                "today": today, "frost": frost,
                "now": now.isoformat(),
            })
            conn.commit()

            result = {"current": current, "longest": longest, "frost_available": frost}
            return {"ok": True, "streak": result}
    except Exception as e:
        log.exception("record_brief_read failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def _attach_narrative(user_id: str, brief: dict) -> None:
    """Attach this week's portfolio perspective from the persisted period row — a
    fast DB read, never the synchronous Sonnet author (that is ~30s and would
    time out the request, leaving the Today surface blank). If today's note
    isn't authored yet, kick off a background author so the next fetch has it;
    the deterministic brief renders immediately meanwhile. Best-effort."""
    try:
        if not brief.get("ok") or brief.get("empty") or brief.get("skipped"):
            return
        from .brief_synthesis import (BRIEF_SYNTHESIS_ENABLED, ensure_note_async,
                                       get_persisted_note, narrative_period_start)
        from ..core.demo_users import is_demo_user

        # Demo copy is curated and deterministic, so it remains available even
        # when paid synthesis is disabled. Existing demo sessions also rotate at
        # the week boundary without waiting for a new session to be seeded.
        if is_demo_user(user_id):
            from .demo_seeder import ensure_demo_weekly_note
            note = ensure_demo_weekly_note(user_id)
        elif BRIEF_SYNTHESIS_ENABLED:
            # The narrative is intentionally stable for the ISO week. Facts
            # beneath it refresh daily; prose changes only when the period rolls.
            note = get_persisted_note(user_id, asof_date=narrative_period_start())
        else:
            return
        if note and note.get("market_take"):
            brief["narrative"] = note
        elif BRIEF_SYNTHESIS_ENABLED and not brief.get("narrative"):
            ensure_note_async(user_id)
    except Exception as e:
        log.warning("morning_brief: attach narrative failed (non-blocking): %s", e)


def _attach_market_snapshot(user_id: str, brief: dict, held_symbols: list | None = None) -> None:
    """Attach the broad-market read ("The market" section). The market part is
    cached market-wide; only the per-user notable-moves exclusion + positioning
    line are computed here. Additive + best-effort — never breaks the brief."""
    try:
        if not brief.get("ok") or brief.get("empty") or brief.get("skipped"):
            return
        from .market_snapshot import MARKET_SNAPSHOT_ENABLED, build_market_snapshot
        if not MARKET_SNAPSHOT_ENABLED:
            return
        syms = held_symbols
        if syms is None:
            # Cache-hit path: re-fetch held symbols cheaply for the per-user bits.
            with get_engine().connect() as c:
                rows = c.execute(text(
                    "SELECT DISTINCT symbol FROM portfolio_positions "
                    "WHERE (user_id = :uid OR user_id IS NULL) AND COALESCE(qty, 0) > 0"
                ), {"uid": user_id}).fetchall()
            syms = [str(r[0]).upper() for r in rows if r[0]]
        snap = build_market_snapshot(held_symbols=syms)
        if snap.get("available"):
            brief["market_snapshot"] = snap
    except Exception as e:
        log.warning("morning_brief: attach market snapshot failed (non-blocking): %s", e)


def _attach_market_only_narrative(brief: dict) -> None:
    """For a no-holdings (market-only) brief: attach Dawo's shared market note if
    it's warm, else warm it in the background. Non-blocking; the deterministic
    market_snapshot headline carries the first (cold) load. Best-effort."""
    try:
        from .brief_synthesis import (
            BRIEF_SYNTHESIS_ENABLED, ensure_market_note_async, get_cached_market_note,
        )
        if not BRIEF_SYNTHESIS_ENABLED:
            return
        note = get_cached_market_note()
        if note:
            brief["narrative"] = note
        else:
            ensure_market_note_async()
    except Exception as e:
        log.warning("morning_brief: attach market-only narrative failed (non-blocking): %s", e)


def generate_morning_brief(user_id: str) -> dict:
    """Assemble the full morning brief. Returns structured dict. Never raises."""
    if not MORNING_BRIEF_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not user_id:
        return {"ok": False, "error": "no_user"}

    cached = _cache_get(user_id)
    if cached:
        _attach_narrative(user_id, cached)
        _attach_market_snapshot(user_id, cached)
        return cached

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Section 1: Portfolio recap
            recap = _build_portfolio_recap(conn, user_id)

            if recap["position_count"] == 0:
                brief = {
                    "ok": True,
                    "empty": True,
                    "reason": "no_positions",
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "facts_cadence": "daily",
                    "facts_as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                }
                if BRIEF_MARKET_ONLY_ENABLED:
                    # Market read + Dawo's market note + (ideas come from the
                    # frontend's own opportunities fetch). The market data is
                    # holdings-independent; the import CTA stays on the frontend.
                    brief["empty"] = False
                    brief["market_only"] = True
                    _attach_market_snapshot(user_id, brief, held_symbols=[])
                    _attach_market_only_narrative(brief)
                return brief

            symbols = [m["symbol"] for m in recap["top_movers"]]
            # Get all held symbols
            all_positions = conn.execute(text(
                "SELECT DISTINCT symbol FROM portfolio_positions "
                "WHERE (user_id = :uid OR user_id IS NULL) AND COALESCE(qty, 0) > 0"
            ), {"uid": user_id}).fetchall()
            all_symbols = [str(r[0]).upper() for r in all_positions if r[0]]

            # Section 2: Thesis health
            thesis_dashboard = compute_thesis_health(user_id, all_symbols)

            # Section 3: Calendar
            calendar = _build_calendar(conn, all_symbols)

            # Section 4: Daily insight
            daily_insight = _build_daily_insight(conn, user_id, all_symbols)

            # Section 5: Suggested action
            suggested_action = _build_suggested_action(
                thesis_dashboard, calendar, recap["top_movers"]
            )

            # Pulse
            pulse = _compute_pulse(
                thesis_dashboard, recap["day_change_pct"], calendar
            )

            # Streak — gamification; off by default (trust-based engagement).
            streak = _get_streak(conn, user_id) if MORNING_BRIEF_STREAKS_ENABLED else dict(_ZERO_STREAK)

        brief = {
            "ok": True,
            "portfolio_recap": recap,
            "thesis_dashboard": thesis_dashboard,
            "calendar": calendar,
            "daily_insight": daily_insight,
            "suggested_action": suggested_action,
            "pulse": pulse,
            "streak": streak,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "facts_cadence": "daily",
            "facts_as_of": recap.get("market_context", {}).get("last_trading_date"),
        }

        _cache_set(user_id, brief)
        _attach_narrative(user_id, brief)
        _attach_market_snapshot(user_id, brief, held_symbols=all_symbols)
        return brief

    except Exception as e:
        log.exception("generate_morning_brief failed: %s", e)
        return {"ok": False, "error": str(e)}
