"""Pipeline Orchestrator — demand-driven data refresh.

Replaces blind cron with smart scheduling:
  1. run_orchestrated_refresh() — called every 15 min by scheduler
  2. ensure_fresh() — called by chat/research routes before analysis
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from ..db import get_engine
from .symbol_priority import (
    get_hot_symbols,
    get_warm_symbols,
    get_cold_symbols,
    is_fresh,
    mark_refreshed,
    get_stale_sources,
    FRESHNESS_HOURS,
    WARM_MAX_AGE_HOURS,
    COLD_MAX_AGE_HOURS,
)

log = logging.getLogger(__name__)

ORCHESTRATOR_ENABLED = os.getenv("ORCHESTRATOR_ENABLED", "1").lower() in ("1", "true", "yes")
ORCHESTRATOR_HOT_BATCH = int(os.getenv("ORCHESTRATOR_HOT_BATCH", "30"))
ORCHESTRATOR_WARM_BATCH = int(os.getenv("ORCHESTRATOR_WARM_BATCH", "20"))
ORCHESTRATOR_COLD_BATCH = int(os.getenv("ORCHESTRATOR_COLD_BATCH", "10"))


def _refresh_consensus(symbol: str, region: str = "us") -> bool:
    """Refresh consensus estimates for a single symbol."""
    try:
        from .consensus_engine import refresh_single_symbol
        result = refresh_single_symbol(symbol, region=region)
        if result:
            mark_refreshed(symbol, "consensus", region)
        return bool(result)
    except Exception as e:
        log.warning("consensus refresh failed for %s: %s", symbol, e)
        return False


def _refresh_price(symbol: str, region: str = "us") -> bool:
    """Refresh price history for a single symbol."""
    try:
        from .price_history import refresh_price_history
        result = refresh_price_history(symbols=[symbol], region=region, lookback_days=5)
        if result.get("ok"):
            mark_refreshed(symbol, "price", region)
        return result.get("ok", False)
    except Exception as e:
        log.warning("price refresh failed for %s: %s", symbol, e)
        return False


def _refresh_technical(symbol: str, region: str = "us") -> bool:
    """Recompute technical signals for a single symbol."""
    try:
        from .technical_signals import compute_technical_signals
        result = compute_technical_signals(symbol, region=region)
        if result:
            mark_refreshed(symbol, "technical", region)
        return bool(result)
    except Exception as e:
        log.warning("technical refresh failed for %s: %s", symbol, e)
        return False


def _refresh_ratings(symbol: str, region: str = "us") -> bool:
    """Refresh sell-side ratings for a single symbol."""
    try:
        from .sell_side_ratings import refresh_ratings_single
        result = refresh_ratings_single(symbol, region=region)
        if result:
            mark_refreshed(symbol, "ratings", region)
        return bool(result)
    except Exception as e:
        log.warning("ratings refresh failed for %s: %s", symbol, e)
        return False


def _refresh_sentiment(symbol: str, region: str = "us") -> bool:
    """Refresh filing sentiment for a single symbol."""
    try:
        from .filing_sentiment import analyze_latest_filing
        result = analyze_latest_filing(symbol)
        if result.get("ok"):
            mark_refreshed(symbol, "sentiment", region)
        return result.get("ok", False)
    except Exception as e:
        log.warning("sentiment refresh failed for %s: %s", symbol, e)
        return False


# Source → refresh function mapping
_REFRESHERS = {
    "consensus": _refresh_consensus,
    "price": _refresh_price,
    "technical": _refresh_technical,
    "ratings": _refresh_ratings,
    "sentiment": _refresh_sentiment,
}


def refresh_stale_sources(symbol: str, sources: list[str] | None = None,
                          max_age_hours: float | None = None, region: str = "us") -> dict[str, bool]:
    """Refresh only stale sources for a symbol. Returns {source: success}."""
    stale = get_stale_sources(symbol, sources, region)
    results = {}
    for source in stale:
        fn = _REFRESHERS.get(source)
        if fn:
            results[source] = fn(symbol, region)
        else:
            log.debug("no refresher for source %s", source)
    return results


def ensure_fresh(symbol: str, sources: list[str] | None = None, region: str = "us") -> dict:
    """Called by chat/research routes before analysis.

    Checks freshness, triggers only stale sources, returns immediately if all fresh.
    Returns {"fresh": bool, "refreshed": [...], "failed": [...]}.
    """
    if not ORCHESTRATOR_ENABLED:
        return {"fresh": True, "refreshed": [], "failed": [], "skipped": True}

    if sources is None:
        sources = ["consensus", "price", "technical", "ratings"]

    stale = get_stale_sources(symbol, sources, region)
    if not stale:
        return {"fresh": True, "refreshed": [], "failed": []}

    refreshed = []
    failed = []
    for source in stale:
        fn = _REFRESHERS.get(source)
        if fn and fn(symbol, region):
            refreshed.append(source)
        else:
            failed.append(source)

    return {
        "fresh": len(failed) == 0,
        "refreshed": refreshed,
        "failed": failed,
    }


def run_orchestrated_refresh(region: str = "us") -> dict:
    """Main orchestration loop. Called every 15 min by scheduler.

    Processes Hot → Warm → Cold in priority order with batch limits.
    Returns summary of what was refreshed.
    """
    if not ORCHESTRATOR_ENABLED:
        return {"ok": True, "skipped": True, "reason": "orchestrator_disabled"}

    started = datetime.now(timezone.utc).isoformat()
    stats = {"hot": 0, "warm": 0, "cold": 0, "refreshed": 0, "failed": 0}

    try:
        # Hot tier — user holdings, daily freshness
        hot = get_hot_symbols(region)[:ORCHESTRATOR_HOT_BATCH]
        for symbol in hot:
            stale = get_stale_sources(symbol, region=region)
            if stale:
                results = refresh_stale_sources(symbol, stale, region=region)
                stats["hot"] += 1
                stats["refreshed"] += sum(1 for v in results.values() if v)
                stats["failed"] += sum(1 for v in results.values() if not v)

        # Warm tier — watchlist, 3-day freshness
        warm = get_warm_symbols(region)[:ORCHESTRATOR_WARM_BATCH]
        warm_sources = ["consensus", "price", "technical"]
        for symbol in warm:
            stale = get_stale_sources(symbol, warm_sources, region=region)
            if stale:
                results = refresh_stale_sources(symbol, stale, region=region)
                stats["warm"] += 1
                stats["refreshed"] += sum(1 for v in results.values() if v)
                stats["failed"] += sum(1 for v in results.values() if not v)

        # Cold tier — screened universe, weekly, consensus only
        cold = get_cold_symbols(top_n=ORCHESTRATOR_COLD_BATCH, region=region)
        for symbol in cold:
            if not is_fresh(symbol, "consensus", max_age_hours=COLD_MAX_AGE_HOURS, region=region):
                if _refresh_consensus(symbol, region):
                    stats["cold"] += 1
                    stats["refreshed"] += 1
                else:
                    stats["failed"] += 1

        return {
            "ok": True,
            "started": started,
            "finished": datetime.now(timezone.utc).isoformat(),
            "stats": stats,
        }
    except Exception as e:
        log.exception("run_orchestrated_refresh failed: %s", e)
        return {"ok": False, "error": str(e), "stats": stats}


def promote_symbols_to_hot(symbols: list[str], region: str = "us") -> dict:
    """Called when user uploads portfolio — immediately queues refresh for new holdings."""
    if not ORCHESTRATOR_ENABLED:
        return {"ok": True, "skipped": True}

    refreshed = 0
    for symbol in symbols[:50]:  # cap at 50
        stale = get_stale_sources(symbol, ["consensus", "price", "technical"], region=region)
        if stale:
            results = refresh_stale_sources(symbol, stale, region=region)
            refreshed += sum(1 for v in results.values() if v)

    return {"ok": True, "promoted": len(symbols), "refreshed": refreshed}
