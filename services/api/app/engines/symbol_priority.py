"""Symbol Priority Manager — demand-driven DATA REFRESH scheduling.

This module governs how often raw financial data (fundamentals, filings,
prices, consensus) is re-pulled, NOT which symbols get Lead Analyst
analysis. Callers:

  - `pipeline_orchestrator.py` — batches refresh work across hot/warm/cold
  - `routes/health.py` — surfaces stale-source reports
  - ~10 engines that call `mark_refreshed(sym, source)` after fetching data
  - `workers/scheduler.py` — two non-analyst jobs for data refresh

**NOT used by the analysis pipeline anymore.** The single source of truth
for "which symbols get Lead Analyst" is
`analysis_eligibility.get_analysis_eligible_symbols()` — Pro holdings ∪
top-N screener opportunities. Do not call `get_hot_symbols` /
`get_warm_symbols` / `get_cold_symbols` for analysis selection; they're
data-refresh tiers with different semantics (e.g. global, not per-user).

Tiers (data-refresh cadence, not analysis depth):
  Hot  (daily)   — user holdings + active coverage + near-earnings
  Warm (3 days)  — watchlist + recently researched
  Cold (weekly)  — top screened for ideas discovery
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


def _is_lifecycle_active() -> bool:
    """Check if symbol_lifecycle redirects are active (delegated to coverage_manager)."""
    try:
        from .coverage_manager import _is_lifecycle_active as _check
        return _check()
    except Exception:
        return False

# Freshness thresholds in hours
FRESHNESS_HOURS = {
    "consensus": 24,
    "price": 2,
    "technical": 4,
    "options_flow_sentiment": 24,  # intraday positioning — refresh daily

    "sentiment": 168,     # 7 days — changes only on new filings
    "ratings": 24,
    "forensic": 168,      # 7 days
    "driver_kpis": 168,   # 7 days -- KPI observations for the driver model (Phase 2); new on a filing or call
    "institutional": 168, # 7 days
    "comps": 168,         # 7 days — comparable companies
    "insider": 168,       # 7 days — insider transactions
    "forward_model": 168, # 7 days — forward valuation model
    "etf_constituents": 168, # 7 days — ETF holdings change slowly
    "etf_analysis": 168,     # 7 days — ETF analysis (expense, performance, quality)
    # ── Cron / event-driven sources (NO per-symbol pipeline_orchestrator
    #    _REFRESHERS entry by design — staleness windows only; population is via
    #    dedicated scheduler jobs or event-driven reanalysis). get_stale_sources
    #    for these is a harmless debug-log no-op in the orchestrator.
    "analyst_debate": 336,   # 14 days — full adversarial debate (event-driven refresh)
    "lead_analyst": 336,     # 14 days — Lead Analyst agentic loop (event-driven refresh)
    "superinvestor": 720,    # 30 days — 13F quarterly; job_superinvestor_refresh (weekly cron)
    "supply_chain": 2160,    # 90 days — filing cadence; job_supply_chain_refresh (monthly cron)
    "fund_flow": 24,         # daily — ETF dollar volume; job_fund_flow_refresh (daily cron)
}

WARM_MAX_AGE_HOURS = 72  # 3 days
COLD_MAX_AGE_HOURS = 168  # 7 days

SYMBOL_PRIORITY_ENABLED = os.getenv("SYMBOL_PRIORITY_ENABLED", "1").lower() in ("1", "true", "yes")


def get_hot_symbols(region: str = "us") -> list[str]:
    """Union of deep_covered + covered symbols (via symbol_lifecycle).

    Delegates to symbol_lifecycle for the core query, then adds
    near-earnings symbols for backward compat.
    """
    if not SYMBOL_PRIORITY_ENABLED:
        return []
    if _is_lifecycle_active():
        try:
            from .symbol_lifecycle import get_hot_symbols_compat
            hot = set(get_hot_symbols_compat(region))
            # Still add near-earnings (lifecycle doesn't track this yet)
            try:
                eng = get_engine()
                with eng.connect() as conn:
                    cutoff = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
                    earnings = conn.execute(text("""
                        SELECT DISTINCT symbol FROM earnings_calendar
                        WHERE report_date <= :cutoff AND report_date >= :today
                    """), {"cutoff": cutoff, "today": datetime.now(timezone.utc).date().isoformat()}).fetchall()
                    hot.update(r[0] for r in earnings)
            except Exception:
                pass
            return sorted(hot)
        except Exception:
            pass
    # Fallback to original implementation
    try:
        eng = get_engine()
        with eng.connect() as conn:
            holdings = conn.execute(text("""
                SELECT DISTINCT symbol FROM portfolio_positions
                WHERE symbol IS NOT NULL
            """)).fetchall()
            hot = {r[0] for r in holdings}
            try:
                coverage = conn.execute(text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'active_coverage' AND removed_at IS NULL
                """)).fetchall()
                hot.update(r[0] for r in coverage)
            except Exception:
                pass
            return sorted(hot)
    except Exception as e:
        log.warning("get_hot_symbols failed: %s", e)
        return []


def get_warm_symbols(region: str = "us") -> list[str]:
    """Tracked symbols (via symbol_lifecycle), excluding hot."""
    if not SYMBOL_PRIORITY_ENABLED:
        return []
    if _is_lifecycle_active():
        try:
            from .symbol_lifecycle import get_warm_symbols_compat
            return get_warm_symbols_compat(region)
        except Exception:
            pass
    # Fallback to original implementation
    try:
        eng = get_engine()
        hot = set(get_hot_symbols(region))
        with eng.connect() as conn:
            warm = set()
            try:
                watching = conn.execute(text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'watching' AND removed_at IS NULL
                """)).fetchall()
                warm.update(r[0] for r in watching)
            except Exception:
                pass
            try:
                cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
                recent = conn.execute(text("""
                    SELECT DISTINCT symbol FROM analyst_rankings
                    WHERE run_ts >= :cutoff
                """), {"cutoff": cutoff}).fetchall()
                warm.update(r[0] for r in recent)
            except Exception:
                pass
            return sorted(warm - hot)
    except Exception as e:
        log.warning("get_warm_symbols failed: %s", e)
        return []


def get_cold_symbols(top_n: int = 50, region: str = "us") -> list[str]:
    """Indexed symbols (via symbol_lifecycle), capped at top_n."""
    if not SYMBOL_PRIORITY_ENABLED:
        return []
    if _is_lifecycle_active():
        try:
            from .symbol_lifecycle import get_cold_symbols_compat
            return get_cold_symbols_compat(top_n=top_n, region=region)
        except Exception:
            pass
    # Fallback to original implementation
    try:
        eng = get_engine()
        hot = set(get_hot_symbols(region))
        warm = set(get_warm_symbols(region))
        exclude = hot | warm
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol FROM user_screener_rankings
                WHERE region = :region
                ORDER BY user_rank ASC
                LIMIT :limit
            """), {"region": region, "limit": top_n + len(exclude)}).fetchall()
            cold = [r[0] for r in rows if r[0] not in exclude]
            return cold[:top_n]
    except Exception as e:
        log.warning("get_cold_symbols failed: %s", e)
        return []


def is_fresh(symbol: str, source: str, max_age_hours: float | None = None, region: str = "us") -> bool:
    """Check if data for (symbol, source) is fresh enough."""
    if max_age_hours is None:
        max_age_hours = FRESHNESS_HOURS.get(source, 24)
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT last_refreshed FROM data_freshness
                WHERE symbol = :sym AND source = :src AND region = :region
            """), {"sym": symbol, "src": source, "region": region}).fetchone()
            if not row or not row[0]:
                return False
            last = row[0]
            if isinstance(last, str):
                last = datetime.fromisoformat(last.replace("Z", "+00:00"))
            cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
            return last >= cutoff
    except Exception:
        return False


def mark_refreshed(symbol: str, source: str, region: str = "us") -> None:
    """Update freshness timestamp after successful refresh.

    Phase 7.16c: also resets `consecutive_failures` to 0 so a successful
    refresh clears a previously-failing symbol from the "refresh failing"
    dashboard cohort.
    """
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc).isoformat()
        max_age = FRESHNESS_HOURS.get(source, 24)
        next_due = (datetime.now(timezone.utc) + timedelta(hours=max_age)).isoformat()
        with eng.connect() as conn:
            if conn.engine.dialect.name == "sqlite":
                # SQLite INSERT OR REPLACE can't selectively update columns,
                # so we UPDATE first then INSERT if no row.
                res = conn.execute(text("""
                    UPDATE data_freshness
                    SET last_refreshed = :now,
                        next_due = :next,
                        consecutive_failures = 0
                    WHERE symbol = :sym AND source = :src AND region = :region
                """), {"sym": symbol, "src": source, "region": region, "now": now, "next": next_due})
                if getattr(res, "rowcount", 0) == 0:
                    conn.execute(text("""
                        INSERT INTO data_freshness
                          (symbol, source, region, last_refreshed, next_due, consecutive_failures)
                        VALUES (:sym, :src, :region, :now, :next, 0)
                    """), {"sym": symbol, "src": source, "region": region, "now": now, "next": next_due})
            else:
                conn.execute(text("""
                    INSERT INTO data_freshness
                      (symbol, source, region, last_refreshed, next_due, consecutive_failures)
                    VALUES (:sym, :src, :region, :now, :next, 0)
                    ON CONFLICT (symbol, source, region) DO UPDATE
                    SET last_refreshed = :now,
                        next_due = :next,
                        consecutive_failures = 0
                """), {"sym": symbol, "src": source, "region": region, "now": now, "next": next_due})
            conn.commit()
    except Exception as e:
        log.warning("mark_refreshed(%s, %s) failed: %s", symbol, source, e)


def mark_failed(symbol: str, source: str, region: str = "us") -> None:
    """Phase 7.16c: record a failed refresh attempt.

    Upserts a `data_freshness` row with `last_failure_at=now` and
    `consecutive_failures += 1`. Does NOT bump `last_refreshed` — the
    row still looks stale to the orchestrator, which is what we want
    (keep retrying), but operators can now distinguish "never tried"
    from "tried and failing" via the new columns.

    After `consecutive_failures >= 5` the dashboard should flag the
    symbol as "refresh failing" instead of silent staleness.
    """
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc).isoformat()
        with eng.connect() as conn:
            if conn.engine.dialect.name == "sqlite":
                res = conn.execute(text("""
                    UPDATE data_freshness
                    SET last_failure_at = :now,
                        consecutive_failures = COALESCE(consecutive_failures, 0) + 1
                    WHERE symbol = :sym AND source = :src AND region = :region
                """), {"sym": symbol, "src": source, "region": region, "now": now})
                if getattr(res, "rowcount", 0) == 0:
                    conn.execute(text("""
                        INSERT INTO data_freshness
                          (symbol, source, region, last_failure_at, consecutive_failures)
                        VALUES (:sym, :src, :region, :now, 1)
                    """), {"sym": symbol, "src": source, "region": region, "now": now})
            else:
                conn.execute(text("""
                    INSERT INTO data_freshness
                      (symbol, source, region, last_failure_at, consecutive_failures)
                    VALUES (:sym, :src, :region, :now, 1)
                    ON CONFLICT (symbol, source, region) DO UPDATE
                    SET last_failure_at = :now,
                        consecutive_failures = COALESCE(data_freshness.consecutive_failures, 0) + 1
                """), {"sym": symbol, "src": source, "region": region, "now": now})
            conn.commit()
    except Exception as e:
        log.warning("mark_failed(%s, %s) failed: %s", symbol, source, e)


def get_stale_sources(symbol: str, sources: list[str] | None = None, region: str = "us") -> list[str]:
    """Return which sources are stale for a symbol."""
    if sources is None:
        sources = list(FRESHNESS_HOURS.keys())
    return [s for s in sources if not is_fresh(symbol, s, region=region)]
