# app/evals/conviction_accuracy.py
"""Conviction accuracy: % of BUY calls that beat SPY over a fixed holding period.

This is the North Star metric for research quality.

Usage:
    result = compute_conviction_accuracy(region="us", days=90)
    freshness = compute_ops_data_freshness()

Used by:
    - GET /engines/ops/conviction-accuracy (route)
    - eval_runner._check_launch_gates (G1 and G6)
"""
from __future__ import annotations

import logging
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..data.market_data import fetch_daily_history  # noqa: E402 — module-level for testability

log = logging.getLogger(__name__)

_BENCHMARK = "SPY"
_MIN_CALLS = 5  # minimum BUY calls needed to report a hit_rate

# Conviction buckets for breakdown
_BUCKETS: list[tuple[int, int, str]] = [
    (50, 60, "50-60"),
    (60, 70, "60-70"),
    (70, 80, "70-80"),
    (80, 90, "80-90"),
    (90, 101, "90-100"),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=timezone.utc) if raw.tzinfo is None else raw
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except Exception:
        return None


def _price_on_or_before(price_list: list[tuple[str, float]], date_str: str) -> float | None:
    """Return the latest close price on or before date_str from a sorted list of (date, close)."""
    if not price_list:
        return None
    dates = [p[0] for p in price_list]
    idx = bisect_right(dates, date_str) - 1
    return price_list[idx][1] if idx >= 0 else None


def _price_on_or_after(price_list: list[tuple[str, float]], date_str: str) -> float | None:
    """Return the earliest close price on or after date_str from a sorted list of (date, close)."""
    if not price_list:
        return None
    dates = [p[0] for p in price_list]
    idx = bisect_left(dates, date_str)
    return price_list[idx][1] if idx < len(price_list) else None


# ---------------------------------------------------------------------------
# Main: conviction accuracy vs SPY
# ---------------------------------------------------------------------------

def compute_conviction_accuracy(
    region: str = "us",
    days: int = 90,
) -> dict[str, Any]:
    """Compute the % of POSITIVE (BUY) analyst calls that beat SPY over `days`.

    Only evaluates calls where the full holding period has elapsed:
        run_ts + days <= now

    Returns:
    {
        "period_days": 90,
        "total_calls": 45,
        "evaluated": 30,
        "buy_beat_sp500": 18,
        "hit_rate": 0.60,         # None if < _MIN_CALLS
        "avg_alpha": 0.032,       # None if no SPY data
        "spy_available": True,
        "by_conviction_bucket": {
            "60-70": {"calls": 10, "hit_rate": 0.50},
            ...
        },
        "skipped": False,         # True when insufficient data
    }
    """
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)

        # Only evaluate calls where the full period has elapsed
        mature_cutoff = (now - timedelta(days=days)).isoformat()

        reg_filter = "AND region = :region" if region else ""
        params: dict[str, Any] = {"cutoff": mature_cutoff}
        if region:
            params["region"] = region

        # 1. Fetch all matured BUY calls
        with eng.connect() as conn:
            try:
                rows = conn.execute(text(f"""
                    SELECT symbol, conviction, run_ts
                    FROM analyst_rankings
                    WHERE analyst_view = 'POSITIVE'
                      AND run_ts <= :cutoff
                      AND conviction IS NOT NULL
                      {reg_filter}
                    ORDER BY run_ts DESC
                    LIMIT 2000
                """), params).mappings().all()
            except Exception as exc:
                log.warning("compute_conviction_accuracy: analyst_rankings query failed: %s", exc)
                return {
                    "period_days": days, "total_calls": 0, "evaluated": 0,
                    "buy_beat_sp500": 0, "hit_rate": None, "avg_alpha": None,
                    "spy_available": False, "by_conviction_bucket": {},
                    "skipped": True, "reason": str(exc),
                }

        total_calls = len(rows)
        if total_calls < _MIN_CALLS:
            return {
                "period_days": days, "total_calls": total_calls, "evaluated": 0,
                "buy_beat_sp500": 0, "hit_rate": None, "avg_alpha": None,
                "spy_available": False, "by_conviction_bucket": {},
                "skipped": True, "reason": "insufficient_data",
            }

        # 2. Batch-fetch prices for all relevant symbols + SPY
        # Date range: from earliest run_ts to latest exit_ts (run_ts + days)
        run_dts: list[tuple[str, int, datetime]] = []
        for row in rows:
            run_dt = _parse_dt(row["run_ts"])
            if run_dt is None:
                continue
            run_dts.append((str(row["symbol"]), int(row["conviction"]), run_dt))

        if not run_dts:
            return {
                "period_days": days, "total_calls": total_calls, "evaluated": 0,
                "buy_beat_sp500": 0, "hit_rate": None, "avg_alpha": None,
                "spy_available": False, "by_conviction_bucket": {},
                "skipped": True, "reason": "no_valid_run_ts",
            }

        all_syms = list({sym for sym, _, _ in run_dts} | {_BENCHMARK})
        min_date = min(dt.strftime("%Y-%m-%d") for _, _, dt in run_dts)
        max_exit = max(
            (dt + timedelta(days=days)).strftime("%Y-%m-%d") for _, _, dt in run_dts
        )

        # Ensure SPY is in market_price_daily by fetching via market_data if missing
        prices: dict[str, list[tuple[str, float]]] = defaultdict(list)
        with eng.connect() as conn:
            try:
                sym_binds = ", ".join(f":s{i}" for i in range(len(all_syms)))
                price_rows = conn.execute(
                    text(f"""
                        SELECT symbol, ts, close
                        FROM market_price_daily
                        WHERE symbol IN ({sym_binds})
                          AND ts >= :min_d AND ts <= :max_d
                        ORDER BY symbol, ts ASC
                    """),
                    {**{f"s{i}": s for i, s in enumerate(all_syms)},
                     "min_d": min_date, "max_d": max_exit},
                ).fetchall()
                for pr in price_rows:
                    sym = str(pr[0])
                    date_str = str(pr[1])[:10]
                    close = float(pr[2]) if pr[2] is not None else None
                    if close is not None and close > 0:
                        prices[sym].append((date_str, close))
            except Exception as exc:
                log.warning("compute_conviction_accuracy: price batch fetch failed: %s", exc)

        # If SPY has no data, attempt a live fetch to populate market_price_daily
        if not prices.get(_BENCHMARK):
            try:
                spy_rows = fetch_daily_history(_BENCHMARK, lookback_days=max(days + 30, 400))
                for sr in spy_rows:
                    date_str = str(sr.get("ts", ""))[:10]
                    close_val = sr.get("close")
                    if date_str and close_val and float(close_val) > 0:
                        prices[_BENCHMARK].append((date_str, float(close_val)))
                prices[_BENCHMARK].sort(key=lambda x: x[0])
                if prices[_BENCHMARK]:
                    log.info("compute_conviction_accuracy: fetched %d SPY rows via market_data",
                             len(prices[_BENCHMARK]))
            except Exception as exc:
                log.warning("compute_conviction_accuracy: SPY live fetch failed: %s", exc)

        spy_available = len(prices.get(_BENCHMARK, [])) > 0

        # 3. Compute returns in Python
        beaten = 0
        evaluated = 0
        alphas: list[float] = []
        bucket_results: dict[str, list[bool]] = defaultdict(list)  # label -> list of beat bools

        for sym, conviction, run_dt in run_dts:
            entry_date = run_dt.strftime("%Y-%m-%d")
            exit_date = (run_dt + timedelta(days=days)).strftime("%Y-%m-%d")

            p_entry = _price_on_or_before(prices.get(sym, []), entry_date)
            p_exit = _price_on_or_after(prices.get(sym, []), exit_date)
            if p_entry is None or p_exit is None or p_entry <= 0:
                continue
            stock_ret = (p_exit - p_entry) / p_entry

            spy_ret: float | None = None
            if spy_available:
                sp_entry = _price_on_or_before(prices.get(_BENCHMARK, []), entry_date)
                sp_exit = _price_on_or_after(prices.get(_BENCHMARK, []), exit_date)
                if sp_entry and sp_exit and sp_entry > 0:
                    spy_ret = (sp_exit - sp_entry) / sp_entry

            # "Beat SPY": stock_ret > spy_ret if spy is available, else stock_ret > 0
            beat = stock_ret > spy_ret if spy_ret is not None else stock_ret > 0
            evaluated += 1
            if beat:
                beaten += 1
            if spy_ret is not None:
                alphas.append(stock_ret - spy_ret)

            # Bucket assignment
            for lo, hi, label in _BUCKETS:
                if lo <= conviction < hi:
                    bucket_results[label].append(beat)
                    break

        if evaluated < _MIN_CALLS:
            return {
                "period_days": days, "total_calls": total_calls, "evaluated": evaluated,
                "buy_beat_sp500": beaten, "hit_rate": None, "avg_alpha": None,
                "spy_available": spy_available, "by_conviction_bucket": {},
                "skipped": True, "reason": "insufficient_price_data",
            }

        hit_rate = round(beaten / evaluated, 4)
        avg_alpha = round(sum(alphas) / len(alphas), 4) if alphas else None

        by_bucket: dict[str, dict] = {}
        for _, _, label in _BUCKETS:
            beats = bucket_results.get(label, [])
            if len(beats) >= 3:
                by_bucket[label] = {
                    "calls": len(beats),
                    "hit_rate": round(sum(beats) / len(beats), 4),
                }

        return {
            "period_days": days,
            "total_calls": total_calls,
            "evaluated": evaluated,
            "buy_beat_sp500": beaten,
            "hit_rate": hit_rate,
            "avg_alpha": avg_alpha,
            "spy_available": spy_available,
            "by_conviction_bucket": by_bucket,
            "skipped": False,
        }

    except Exception as exc:
        log.exception("compute_conviction_accuracy failed: %s", exc)
        return {
            "period_days": days, "total_calls": 0, "evaluated": 0,
            "buy_beat_sp500": 0, "hit_rate": None, "avg_alpha": None,
            "spy_available": False, "by_conviction_bucket": {},
            "skipped": True, "reason": str(exc),
        }


# ---------------------------------------------------------------------------
# Ops data freshness check (used by G6 launch gate)
# ---------------------------------------------------------------------------

# Thresholds (hours)
_FRESH_ANALYST_HOURS = 48
_FRESH_SCREENER_DAYS = 8
_FRESH_EARNINGS_HOURS = 6


def compute_ops_data_freshness() -> dict[str, Any]:
    """Check whether key data tables have fresh data.

    Used by the G6 launch gate in eval_runner.

    Returns:
    {
        "analyst_rankings_age_hours": 14.2,
        "analyst_rankings_fresh": True,
        "screener_age_hours": 36.0,
        "screener_fresh": True,
        "earnings_events_age_hours": 3.1,
        "earnings_events_fresh": True,
        "overall_fresh": True,
        "stale_components": [],
    }
    """
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc)
        stale: list[str] = []

        def _age_hours(ts_raw: Any) -> float | None:
            if ts_raw is None:
                return None
            dt = _parse_dt(ts_raw)
            if dt is None:
                return None
            return (now - dt).total_seconds() / 3600.0

        result: dict[str, Any] = {}

        with eng.connect() as conn:
            # 1. analyst_rankings
            try:
                row = conn.execute(
                    text("SELECT MAX(run_ts) FROM analyst_rankings")
                ).fetchone()
                age = _age_hours(row[0] if row else None)
                fresh = age is not None and age < _FRESH_ANALYST_HOURS
                result["analyst_rankings_age_hours"] = round(age, 1) if age is not None else None
                result["analyst_rankings_fresh"] = fresh
                if not fresh:
                    stale.append("analyst_rankings")
            except Exception as exc:
                conn.rollback()
                log.warning("compute_ops_data_freshness: analyst_rankings check failed: %s", exc)
                result["analyst_rankings_age_hours"] = None
                result["analyst_rankings_fresh"] = False
                stale.append("analyst_rankings")

            # 2. screener (screen_results or screen_universe)
            try:
                screener_row = None
                for tbl in ("screen_results", "screen_universe"):
                    try:
                        screener_row = conn.execute(
                            text(f"SELECT MAX(run_ts) FROM {tbl}")
                        ).fetchone()
                        if screener_row and screener_row[0]:
                            break
                    except Exception:
                        conn.rollback()
                age = _age_hours(screener_row[0] if screener_row else None)
                threshold_hours = _FRESH_SCREENER_DAYS * 24
                fresh = age is not None and age < threshold_hours
                result["screener_age_hours"] = round(age, 1) if age is not None else None
                result["screener_fresh"] = fresh
                if not fresh:
                    stale.append("screener")
            except Exception as exc:
                conn.rollback()
                log.warning("compute_ops_data_freshness: screener check failed: %s", exc)
                result["screener_age_hours"] = None
                result["screener_fresh"] = False
                stale.append("screener")

            # 3. earnings_events (use created_at — fetched_at not in schema)
            try:
                ee_row = conn.execute(
                    text("SELECT MAX(created_at) FROM earnings_events")
                ).fetchone()
                age = _age_hours(ee_row[0] if ee_row else None)
                fresh = age is not None and age < _FRESH_EARNINGS_HOURS
                result["earnings_events_age_hours"] = round(age, 1) if age is not None else None
                result["earnings_events_fresh"] = fresh
                if not fresh:
                    stale.append("earnings_events")
            except Exception as exc:
                conn.rollback()
                log.warning("compute_ops_data_freshness: earnings_events check failed: %s", exc)
                result["earnings_events_age_hours"] = None
                result["earnings_events_fresh"] = False
                stale.append("earnings_events")

        result["overall_fresh"] = len(stale) == 0
        result["stale_components"] = stale
        return result

    except Exception as exc:
        log.exception("compute_ops_data_freshness failed: %s", exc)
        return {
            "analyst_rankings_age_hours": None,
            "analyst_rankings_fresh": False,
            "screener_age_hours": None,
            "screener_fresh": False,
            "earnings_events_age_hours": None,
            "earnings_events_fresh": False,
            "overall_fresh": False,
            "stale_components": ["analyst_rankings", "screener", "earnings_events"],
        }
