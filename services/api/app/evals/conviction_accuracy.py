# app/evals/conviction_accuracy.py
"""Conviction accuracy: % of BUY calls that beat SPY over a fixed holding period.

This is the North Star metric for research quality.

PR-0.4 (Expectations Engine eval hygiene): consolidated onto
verdict_outcomes — the single realized-return backbone (weekly-backfilled,
benchmark-adjusted, maturity-gated; model_version-filtered at READ time in
_verdict_reads, since the writer also keeps sonnet-prescreen rows) —
instead of re-deriving returns from analyst_rankings + market_price_daily
with its own filters. The requested `days` window snaps to the nearest
ledger horizon (90 → 63); `effective_horizon_days` reports what was
measured. Output shape unchanged for the G1 launch gate + ops route.

Usage:
    result = compute_conviction_accuracy(region="us", days=90)
    freshness = compute_ops_data_freshness()

Used by:
    - GET /engines/ops/conviction-accuracy (route)
    - eval_runner._check_launch_gates (G1 and G6)
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ._verdict_reads import fetch_matured_outcomes, nearest_horizon

log = logging.getLogger(__name__)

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


# ---------------------------------------------------------------------------
# Main: conviction accuracy vs SPY
# ---------------------------------------------------------------------------

def compute_conviction_accuracy(
    region: str = "us",
    days: int = 90,
) -> dict[str, Any]:
    """Compute the % of POSITIVE (BUY) analyst calls that beat SPY over `days`.

    Thin read of verdict_outcomes (matured rows only — maturity is stamped at
    backfill time, so no look-ahead). `days` snaps to the nearest ledger
    horizon; `period_days` echoes the request for interface compatibility.

    Returns:
    {
        "period_days": 90,
        "effective_horizon_days": 63,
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
    horizon = nearest_horizon(days)

    def _result(**overrides) -> dict[str, Any]:
        base: dict[str, Any] = {
            "period_days": days, "effective_horizon_days": horizon,
            "total_calls": 0, "evaluated": 0, "buy_beat_sp500": 0,
            "hit_rate": None, "avg_alpha": None, "spy_available": False,
            "by_conviction_bucket": {}, "skipped": True,
        }
        base.update(overrides)
        return base

    try:
        eng = get_engine()
        records = fetch_matured_outcomes(
            eng, horizon_days=horizon, region=region or None,
            views=("POSITIVE",), limit=2000,
        )
        total_calls = len(records)
        if total_calls < _MIN_CALLS:
            return _result(total_calls=total_calls, reason="insufficient_data")

        beaten = 0
        evaluated = 0
        alphas: list[float] = []
        bucket_results: dict[str, list[bool]] = defaultdict(list)
        spy_available = any(r.get("benchmark_return") is not None for r in records)

        for r in records:
            stock_ret = r["realized_return"]
            alpha = r.get("alpha")
            # "Beat SPY": alpha > 0 when the benchmark leg exists, else return > 0
            beat = alpha > 0 if alpha is not None else stock_ret > 0
            evaluated += 1
            if beat:
                beaten += 1
            if alpha is not None:
                alphas.append(alpha)

            conviction = r.get("conviction")
            if conviction is None:
                continue
            for lo, hi, label in _BUCKETS:
                if lo <= int(conviction) < hi:
                    bucket_results[label].append(beat)
                    break

        if evaluated < _MIN_CALLS:
            return _result(total_calls=total_calls, evaluated=evaluated,
                           buy_beat_sp500=beaten, spy_available=spy_available,
                           reason="insufficient_price_data")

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

        return _result(
            total_calls=total_calls, evaluated=evaluated,
            buy_beat_sp500=beaten, hit_rate=hit_rate, avg_alpha=avg_alpha,
            spy_available=spy_available, by_conviction_bucket=by_bucket,
            skipped=False,
        )

    except Exception as exc:
        log.exception("compute_conviction_accuracy failed: %s", exc)
        return _result(reason=str(exc))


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
