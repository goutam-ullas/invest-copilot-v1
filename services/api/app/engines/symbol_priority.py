"""Symbol Priority Manager — demand-driven refresh scheduling.

Maintains a priority queue by scanning user data:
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

# Freshness thresholds in hours
FRESHNESS_HOURS = {
    "consensus": 24,
    "price": 2,
    "technical": 4,
    "sentiment": 168,     # 7 days — changes only on new filings
    "ratings": 24,
    "forensic": 168,      # 7 days
    "institutional": 168, # 7 days
    "comps": 168,         # 7 days — comparable companies
    "insider": 168,       # 7 days — insider transactions
    "forward_model": 168, # 7 days — forward valuation model
    "etf_constituents": 168, # 7 days — ETF holdings change slowly
    "etf_analysis": 168,     # 7 days — ETF analysis (expense, performance, quality)
}

WARM_MAX_AGE_HOURS = 72  # 3 days
COLD_MAX_AGE_HOURS = 168  # 7 days

SYMBOL_PRIORITY_ENABLED = os.getenv("SYMBOL_PRIORITY_ENABLED", "1").lower() in ("1", "true", "yes")


def get_hot_symbols(region: str = "us") -> list[str]:
    """Union of all user holdings + active coverage + near-earnings symbols."""
    if not SYMBOL_PRIORITY_ENABLED:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # User holdings
            holdings = conn.execute(text("""
                SELECT DISTINCT symbol FROM portfolio_positions
                WHERE symbol IS NOT NULL
            """)).fetchall()
            hot = {r[0] for r in holdings}

            # Active coverage
            try:
                coverage = conn.execute(text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'active_coverage' AND removed_at IS NULL
                """)).fetchall()
                hot.update(r[0] for r in coverage)
            except Exception:
                pass

            # Near-earnings (within 5 trading days ≈ 7 calendar days)
            try:
                cutoff = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
                earnings = conn.execute(text("""
                    SELECT DISTINCT symbol FROM earnings_calendar
                    WHERE report_date <= :cutoff AND report_date >= :today
                """), {"cutoff": cutoff, "today": datetime.now(timezone.utc).date().isoformat()}).fetchall()
                hot.update(r[0] for r in earnings)
            except Exception:
                pass

            return sorted(hot)
    except Exception as e:
        log.warning("get_hot_symbols failed: %s", e)
        return []


def get_warm_symbols(region: str = "us") -> list[str]:
    """Watchlist + recently researched symbols not in Hot."""
    if not SYMBOL_PRIORITY_ENABLED:
        return []
    try:
        eng = get_engine()
        hot = set(get_hot_symbols(region))
        with eng.connect() as conn:
            warm = set()
            # Watching tier
            try:
                watching = conn.execute(text("""
                    SELECT DISTINCT symbol FROM coverage_universe
                    WHERE tier = 'watching' AND removed_at IS NULL
                """)).fetchall()
                warm.update(r[0] for r in watching)
            except Exception:
                pass

            # Recently researched (analyst_rankings from last 7 days)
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
    """Top screened symbols not in Hot or Warm."""
    if not SYMBOL_PRIORITY_ENABLED:
        return []
    try:
        eng = get_engine()
        hot = set(get_hot_symbols(region))
        warm = set(get_warm_symbols(region))
        exclude = hot | warm
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol FROM user_screener_rankings
                WHERE region = :region
                ORDER BY rank ASC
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
    """Update freshness timestamp after successful refresh."""
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc).isoformat()
        max_age = FRESHNESS_HOURS.get(source, 24)
        next_due = (datetime.now(timezone.utc) + timedelta(hours=max_age)).isoformat()
        with eng.connect() as conn:
            # Upsert
            if conn.engine.dialect.name == "sqlite":
                conn.execute(text("""
                    INSERT OR REPLACE INTO data_freshness (symbol, source, region, last_refreshed, next_due)
                    VALUES (:sym, :src, :region, :now, :next)
                """), {"sym": symbol, "src": source, "region": region, "now": now, "next": next_due})
            else:
                conn.execute(text("""
                    INSERT INTO data_freshness (symbol, source, region, last_refreshed, next_due)
                    VALUES (:sym, :src, :region, :now, :next)
                    ON CONFLICT (symbol, source, region) DO UPDATE
                    SET last_refreshed = :now, next_due = :next
                """), {"sym": symbol, "src": source, "region": region, "now": now, "next": next_due})
            conn.commit()
    except Exception as e:
        log.warning("mark_refreshed(%s, %s) failed: %s", symbol, source, e)


def get_stale_sources(symbol: str, sources: list[str] | None = None, region: str = "us") -> list[str]:
    """Return which sources are stale for a symbol."""
    if sources is None:
        sources = list(FRESHNESS_HOURS.keys())
    return [s for s in sources if not is_fresh(symbol, s, region=region)]
