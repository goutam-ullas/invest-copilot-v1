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
from ..data.exchange_registry import is_international, INTL_PRICE_ONLY_SOURCES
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

# Benchmark symbols — refreshed every orchestrator cycle for performance chart comparisons
BENCHMARK_SYMBOLS = ["SPY", "QQQ", "IWM", "AGG"]
ORCHESTRATOR_HOT_BATCH = int(os.getenv("ORCHESTRATOR_HOT_BATCH", "30"))
ORCHESTRATOR_WARM_BATCH = int(os.getenv("ORCHESTRATOR_WARM_BATCH", "20"))
ORCHESTRATOR_COLD_BATCH = int(os.getenv("ORCHESTRATOR_COLD_BATCH", "10"))


def _refresh_consensus(symbol: str, region: str = "us") -> bool:
    """Refresh consensus estimates for a single symbol via FMP.

    Phase 7.16f: APPEND-ONLY. The pre-7.16 path did a
    `DELETE FROM consensus_estimates WHERE symbol = :s` before inserting
    fresh rows, which clobbered PIT history and blocked the Phase 7.14
    consensus_pt PIT backtest. Now every refresh appends a new row per
    period_end with a fresh `fetched_at` timestamp, matching the
    nightly `consensus_engine.refresh_consensus_*` cron's semantics.
    `get_latest_consensus()` already reads `ORDER BY fetched_at DESC LIMIT 1`
    per `(symbol, period_end)`, so the extra history doesn't affect any
    current consumer.
    """
    try:
        from ..integrations.fmp import get_analyst_estimates
        from ..db import get_engine as _get_engine
        from sqlalchemy import text as _text
        from datetime import datetime, timezone as _tz

        est = get_analyst_estimates(symbol)
        if not est or not isinstance(est, list) or len(est) == 0:
            return False

        eng = _get_engine()
        now = datetime.now(_tz.utc).isoformat()
        with eng.connect() as conn:
            # Append-only: insert fresh rows per period_end. Duplicates by
            # (symbol, period_end) are expected and desired — they form
            # the revision history that feeds estimate_revisions + PIT.
            for row in est[:5]:
                conn.execute(_text(
                    "INSERT INTO consensus_estimates (symbol, region, period_type, period_end, "
                    "eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, num_analysts, fetched_at) "
                    "VALUES (:sym, :reg, :pt, :pe, :em, :eh, :el, :rm, :na, :fa)"
                ), {
                    "sym": symbol, "reg": region, "pt": "annual",
                    "pe": row.get("date"),
                    "em": row.get("epsAvg"),
                    "eh": row.get("epsHigh"),
                    "el": row.get("epsLow"),
                    "rm": row.get("revenueAvg"),
                    "na": row.get("numAnalystsEps"),
                    "fa": now,
                })
            conn.commit()
        mark_refreshed(symbol, "consensus", region)
        return True
    except Exception as e:
        log.warning("consensus refresh failed for %s: %s", symbol, e)
        return False


def _refresh_price(symbol: str, region: str = "us") -> bool:
    """Refresh daily OHLCV price history for a single symbol via market_data sync."""
    try:
        from ..data.market_data import sync_daily_history
        result = sync_daily_history(symbol, lookback_days=30, region=region)
        if result and result.get("ok"):
            mark_refreshed(symbol, "price", region)
            return True
        return False
    except Exception as e:
        log.warning("price refresh failed for %s: %s", symbol, e)
        return False


def _refresh_technical(symbol: str, region: str = "us") -> bool:
    """Recompute technical signals from latest price history."""
    try:
        from ..data.market_data import fetch_daily_history, compute_price_signals
        history = fetch_daily_history(symbol, lookback_days=400, region=region)
        if history and len(history) >= 20:
            signals = compute_price_signals(history)
            if signals and signals.get("available"):
                mark_refreshed(symbol, "technical", region)
                return True
        return False
    except Exception as e:
        log.warning("technical refresh failed for %s: %s", symbol, e)
        return False


def _refresh_ratings(symbol: str, region: str = "us") -> bool:
    """Refresh sell-side ratings via Finnhub (market_data layer).

    Previously used FMP get_upgrades_downgrades_consensus which returns 404 on
    Starter tier.  Switched to the Finnhub path that the analyst pipeline already
    uses successfully.  Marks freshness even when Finnhub has no coverage for the
    symbol (same pattern as _refresh_sentiment) so the dashboard doesn't show
    perpetual 0%.
    """
    try:
        from ..data.market_data import fetch_sell_side_consensus
        data = fetch_sell_side_consensus(symbol, region=region)
        # Mark refreshed regardless — the symbol was checked.  If Finnhub has
        # no analyst coverage for it, that's valid "no data", not stale data.
        mark_refreshed(symbol, "ratings", region)
        return True
    except Exception as e:
        log.warning("ratings refresh failed for %s: %s", symbol, e)
        return False


def _refresh_sentiment(symbol: str, region: str = "us") -> bool:
    """Refresh filing sentiment for a single symbol (LLM call)."""
    try:
        from .filing_sentiment import run_filing_sentiment
        result = run_filing_sentiment(symbols=[symbol], region=region)
        return result.get("ok", False) and not result.get("skipped", False)
    except Exception as e:
        log.warning("sentiment refresh failed for %s: %s", symbol, e)
        return False


def _refresh_forensic(symbol: str, region: str = "us") -> bool:
    """Refresh forensic signals (Beneish, Piotroski, accruals) for a single symbol."""
    try:
        from .forensic_signals import run_forensic_signals
        result = run_forensic_signals(symbols=[symbol], region=region)
        if result.get("ok"):
            mark_refreshed(symbol, "forensic", region)
            return True
        return False
    except Exception as e:
        log.warning("forensic refresh failed for %s: %s", symbol, e)
        return False


def _refresh_institutional(symbol: str, region: str = "us") -> bool:
    """Refresh 13F institutional ownership for a single symbol."""
    try:
        from .institutional_engine import run_institutional_refresh
        result = run_institutional_refresh(symbols=[symbol], region=region)
        # run_institutional_refresh marks freshness itself when rows land.
        return bool(result.get("ok"))
    except Exception as e:
        log.warning("institutional refresh failed for %s: %s", symbol, e)
        return False


def _refresh_comps(symbol: str, region: str = "us") -> bool:
    """Refresh comparable company analysis for a single symbol."""
    try:
        from .comps_engine import run_comps_engine
        result = run_comps_engine(symbols=[symbol], region=region)
        if result.get("ok"):
            mark_refreshed(symbol, "comps", region)
            return True
        return False
    except Exception as e:
        log.warning("comps refresh failed for %s: %s", symbol, e)
        return False


def _refresh_insider(symbol: str, region: str = "us") -> bool:
    """Refresh insider trading signals for a single symbol."""
    try:
        from .insider_engine import run_insider_refresh
        result = run_insider_refresh(symbols=[symbol], region=region)
        if result.get("ok"):
            mark_refreshed(symbol, "insider", region)
            return True
        return False
    except Exception as e:
        log.warning("insider refresh failed for %s: %s", symbol, e)
        return False


def _refresh_options_flow_sentiment(symbol: str, region: str = "us") -> bool:
    """Refresh the graded options-flow sentiment score for a single symbol."""
    try:
        from .options_flow_sentiment import run_options_flow_sentiment_signals
        result = run_options_flow_sentiment_signals([symbol], region=region)
        if result.get("ok"):
            mark_refreshed(symbol, "options_flow_sentiment", region)
            return True
        return False
    except Exception as e:
        log.warning("options_flow_sentiment refresh failed for %s: %s", symbol, e)
        return False


def _refresh_forward_model(symbol: str, region: str = "us") -> bool:
    """Refresh forward valuation model for a single symbol."""
    try:
        from .forward_model import run_forward_model
        result = run_forward_model(symbols=[symbol], region=region)
        if result.get("ok"):
            mark_refreshed(symbol, "forward_model", region)
            return True
        return False
    except Exception as e:
        log.warning("forward_model refresh failed for %s: %s", symbol, e)
        return False


def _refresh_etf_constituents(symbol: str, region: str = "us") -> bool:
    """Refresh full ETF constituent holdings via FMP for a single symbol."""
    try:
        from .etf_constituents_engine import refresh_etf_constituents, is_etf
        if not is_etf(symbol):
            return False  # Not an ETF, skip silently
        result = refresh_etf_constituents(symbol, region)
        return result.get("ok", False) and not result.get("skipped")
    except Exception as e:
        log.warning("etf_constituents refresh failed for %s: %s", symbol, e)
        return False


def _refresh_etf_analysis(symbol: str, region: str = "us") -> bool:
    """Refresh ETF-native analysis (expense, holdings, performance, quality)."""
    try:
        from .etf_constituents_engine import is_etf
        if not is_etf(symbol):
            return False  # Not an ETF, skip silently
        from .etf_analysis_engine import run_etf_analysis
        result = run_etf_analysis(symbol, region)
        return result.get("ok", False)
    except Exception as e:
        log.warning("etf_analysis refresh failed for %s: %s", symbol, e)
        return False


# Source → refresh function mapping
def _refresh_driver_kpis(symbol: str, region: str = "us") -> bool:
    """KPI observations with provenance for the driver model (Phase 2):
    XBRL-derived margins and growth, segment growth, and transcript-stated
    KPIs admitted only with a verbatim quote. One small-model call per call
    transcript; nothing else spends."""
    try:
        from .drivers.observations import refresh_driver_kpis
        r = refresh_driver_kpis(symbol, region)
        return bool(r.get("ok"))
    except Exception as e:
        log.warning("_refresh_driver_kpis(%s): %s", symbol, e)
        return False


_REFRESHERS = {
    "consensus": _refresh_consensus,
    "price": _refresh_price,
    "technical": _refresh_technical,
    "ratings": _refresh_ratings,
    "sentiment": _refresh_sentiment,
    "forensic": _refresh_forensic,
    "institutional": _refresh_institutional,
    "driver_kpis": _refresh_driver_kpis,
    "comps": _refresh_comps,
    "insider": _refresh_insider,
    "forward_model": _refresh_forward_model,
    "etf_constituents": _refresh_etf_constituents,
    "etf_analysis": _refresh_etf_analysis,
    "options_flow_sentiment": _refresh_options_flow_sentiment,
}


def refresh_stale_sources(symbol: str, sources: list[str] | None = None,
                          max_age_hours: float | None = None, region: str = "us") -> dict[str, bool]:
    """Refresh only stale sources for a symbol. Returns {source: success}.

    Phase 7.16c: on failure, call `mark_failed(symbol, source, region)` so
    the operator can tell "never tried" from "tried and failing" via the new
    `data_freshness.consecutive_failures` column.
    """
    from .symbol_priority import mark_failed as _mark_failed
    stale = get_stale_sources(symbol, sources, region)
    results = {}
    for source in stale:
        fn = _REFRESHERS.get(source)
        if fn:
            ok = fn(symbol, region)
            results[source] = ok
            if not ok:
                try:
                    _mark_failed(symbol, source, region)
                except Exception as _e:
                    log.debug("mark_failed(%s, %s) failed: %s", symbol, source, _e)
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

    # International symbols only get price data — no analyst pipeline
    if is_international(symbol):
        sources = INTL_PRICE_ONLY_SOURCES
    elif sources is None:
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


COVERED_UNIVERSE_REFRESH_ENABLED = os.getenv("COVERED_UNIVERSE_REFRESH_ENABLED", "1").lower() in ("1", "true", "yes")


def run_orchestrated_refresh(region: str = "us") -> dict:
    """Main orchestration loop. Called every 15 min by scheduler.

    Phase 7.16b: when COVERED_UNIVERSE_REFRESH_ENABLED=1 (default), reads
    from the canonical `get_covered_universe()` — held symbols refresh
    UNBOUNDED (no 30-symbol cap), opportunities refresh top-N (default 200),
    and recently_researched (Pro on-demand TTL cohort) refresh unbounded.

    Legacy hot/warm/cold tier slicing is preserved behind the flag as a
    rollback path. Kill switch: set COVERED_UNIVERSE_REFRESH_ENABLED=0 in
    env. Post-smoke + Phase 7.16e retires the legacy path.
    """
    if not ORCHESTRATOR_ENABLED:
        return {"ok": True, "skipped": True, "reason": "orchestrator_disabled"}

    started = datetime.now(timezone.utc).isoformat()
    stats = {"held": 0, "opportunities": 0, "recently_researched": 0, "refreshed": 0, "failed": 0}

    try:
        # Benchmark tier — always keep comparison symbols fresh for perf charts
        for bsym in BENCHMARK_SYMBOLS:
            if not is_fresh(bsym, "price", region=region):
                try:
                    _refresh_price(bsym, region)
                    mark_refreshed(bsym, "price", region=region)
                    stats["refreshed"] += 1
                except Exception:
                    stats["failed"] += 1

        if COVERED_UNIVERSE_REFRESH_ENABLED:
            # ── Phase 7.16b path ────────────────────────────────────────
            from .covered_universe import get_covered_universe
            cov = get_covered_universe(region=region)
            # Held: unbounded. These are Pro portfolios — every symbol must
            # refresh every cycle, no matter how many there are. BA/CSCO/LLY
            # starvation bug = fixed.
            for symbol in cov["held"]:
                allowed = INTL_PRICE_ONLY_SOURCES if is_international(symbol) else None
                stale = get_stale_sources(symbol, allowed, region=region)
                if stale:
                    results = refresh_stale_sources(symbol, stale, region=region)
                    stats["held"] += 1
                    stats["refreshed"] += sum(1 for v in results.values() if v)
                    stats["failed"] += sum(1 for v in results.values() if not v)

            # Recently researched — Pro on-demand TTL cohort. Similar
            # priority to held; typically <50 symbols.
            rr_sources = ["consensus", "price", "technical", "ratings"]
            for symbol in cov["recently_researched"]:
                # Skip symbols already covered as held to avoid double-refresh.
                if symbol in cov["held"]:
                    continue
                stale = get_stale_sources(symbol, rr_sources, region=region)
                if stale:
                    results = refresh_stale_sources(symbol, stale, region=region)
                    stats["recently_researched"] += 1
                    stats["refreshed"] += sum(1 for v in results.values() if v)
                    stats["failed"] += sum(1 for v in results.values() if not v)

            # Opportunities — top-N by universe_scorer composite. Cheaper
            # refresh set (consensus only is the most common stale signal).
            opp_sources = ["consensus", "price", "technical"]
            for symbol in cov["opportunities"]:
                if symbol in cov["held"] or symbol in cov["recently_researched"]:
                    continue
                stale = get_stale_sources(symbol, opp_sources, region=region)
                if stale:
                    results = refresh_stale_sources(symbol, stale, region=region)
                    stats["opportunities"] += 1
                    stats["refreshed"] += sum(1 for v in results.values() if v)
                    stats["failed"] += sum(1 for v in results.values() if not v)
        else:
            # ── Legacy hot/warm/cold path (kill switch) ────────────────
            hot = get_hot_symbols(region)[:ORCHESTRATOR_HOT_BATCH]
            for symbol in hot:
                allowed_sources = INTL_PRICE_ONLY_SOURCES if is_international(symbol) else None
                stale = get_stale_sources(symbol, allowed_sources, region=region)
                if stale:
                    results = refresh_stale_sources(symbol, stale, region=region)
                    stats["held"] += 1  # reuse same field name for dashboard
                    stats["refreshed"] += sum(1 for v in results.values() if v)
                    stats["failed"] += sum(1 for v in results.values() if not v)

            warm = get_warm_symbols(region)[:ORCHESTRATOR_WARM_BATCH]
            warm_sources = ["consensus", "price", "technical"]
            for symbol in warm:
                stale = get_stale_sources(symbol, warm_sources, region=region)
                if stale:
                    results = refresh_stale_sources(symbol, stale, region=region)
                    stats["opportunities"] += 1
                    stats["refreshed"] += sum(1 for v in results.values() if v)
                    stats["failed"] += sum(1 for v in results.values() if not v)

            cold = get_cold_symbols(top_n=ORCHESTRATOR_COLD_BATCH, region=region)
            for symbol in cold:
                if not is_fresh(symbol, "consensus", max_age_hours=COLD_MAX_AGE_HOURS, region=region):
                    if _refresh_consensus(symbol, region):
                        stats["opportunities"] += 1
                        stats["refreshed"] += 1
                    else:
                        stats["failed"] += 1

        return {
            "ok": True,
            "started": started,
            "finished": datetime.now(timezone.utc).isoformat(),
            "mode": "covered_universe" if COVERED_UNIVERSE_REFRESH_ENABLED else "legacy_hot_warm_cold",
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
    for symbol in symbols:  # no cap — lifecycle handles prioritization
        sources = INTL_PRICE_ONLY_SOURCES if is_international(symbol) else ["consensus", "price", "technical"]
        stale = get_stale_sources(symbol, sources, region=region)
        if stale:
            results = refresh_stale_sources(symbol, stale, region=region)
            refreshed += sum(1 for v in results.values() if v)

    return {"ok": True, "promoted": len(symbols), "refreshed": refreshed}
