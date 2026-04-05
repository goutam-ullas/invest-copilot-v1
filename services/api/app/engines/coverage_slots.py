"""Coverage slot allocation: determines which symbols each user gets analyzed.

Flat cap per tier:
  Starter (free): 30 slots total (holdings + opportunity ideas)
  Pro ($19/mo):   75 slots total
  Add-on:         +25 slots for $5/mo (config-driven, no Stripe yet)

Holdings always get priority — filled first by portfolio weight descending.
Remaining slots go to gap-filling opportunities sourced from the screener.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

# ── Tunables ──────────────────────────────────────────────────────────────────
COVERAGE_CAP_STARTER = int(os.getenv("COVERAGE_CAP_STARTER", "30"))
COVERAGE_CAP_PRO = int(os.getenv("COVERAGE_CAP_PRO", "75"))
COVERAGE_CAP_ADVISOR = int(os.getenv("COVERAGE_CAP_ADVISOR", "200"))
COVERAGE_ADDON_SIZE = int(os.getenv("COVERAGE_ADDON_SIZE", "25"))

# Sector gap: max candidates per missing sector
GAP_PICKS_PER_SECTOR = int(os.getenv("COVERAGE_GAP_PICKS_PER_SECTOR", "3"))
# Diversifier picks for high-concentration portfolios
DIVERSIFIER_PICKS = int(os.getenv("COVERAGE_DIVERSIFIER_PICKS", "5"))

# GICS sectors that a diversified portfolio should have exposure to
BENCHMARK_SECTORS = {
    "Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
    "Consumer Defensive", "Industrials", "Energy", "Utilities",
    "Real Estate", "Basic Materials", "Communication Services",
}


def _safe_float(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


# ── Coverage cap ──────────────────────────────────────────────────────────────

def get_coverage_cap(user_id: str) -> int:
    """Return the total coverage slot cap for a user based on their plan."""
    try:
        from .billing import get_user_plan
        plan = get_user_plan(user_id)
        tier = plan.get("tier", "starter")
        if tier == "advisor":
            return COVERAGE_CAP_ADVISOR
        if tier in ("pro", "investor"):
            return COVERAGE_CAP_PRO
        return COVERAGE_CAP_STARTER
    except Exception:
        return COVERAGE_CAP_STARTER


# ── Holdings by weight ────────────────────────────────────────────────────────

def get_user_holdings_by_weight(user_id: str, region: str = "us") -> list[dict]:
    """Return user's portfolio holdings sorted by weight descending."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, mkt_value, qty, avg_cost
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND symbol IS NOT NULL
            """), {"uid": user_id}).fetchall()

            if not rows:
                return []

            # Pre-fetch latest market prices for fallback
            _price_map: dict[str, float] = {}
            needs_price = [str(r[0]).upper() for r in rows
                           if r[1] is None or float(r[1] or 0) <= 0]
            if needs_price:
                try:
                    from .portfolio_metrics import _latest_price_by_symbol
                    _price_map = _latest_price_by_symbol(region, needs_price)
                except Exception:
                    pass

            # Compute weights — use latest market price > avg_cost > 0
            def _val(r):
                if r[1] is not None and float(r[1]) > 0:
                    return float(r[1])
                sym = str(r[0]).upper()
                qty = float(r[2] or 0)
                latest = _price_map.get(sym, 0)
                if latest > 0:
                    return qty * latest
                cost = float(r[3] or 0)
                return qty * cost

            total = sum(_val(r) for r in rows)
            holdings = []
            for r in rows:
                val = _val(r)
                holdings.append({
                    "symbol": r[0],
                    "mkt_value": val,
                    "weight": val / total if total > 0 else 0,
                    "slot_type": "holding",
                })

            # Sort by weight descending
            holdings.sort(key=lambda h: h["weight"], reverse=True)
            return holdings
    except Exception as e:
        log.warning("get_user_holdings_by_weight failed: %s", e)
        return []


# ── Gap diagnosis ─────────────────────────────────────────────────────────────

def diagnose_portfolio_gaps(user_id: str, region: str = "us") -> dict:
    """Identify what's missing or imbalanced in the user's portfolio."""
    try:
        from .portfolio_xray import compute_portfolio_xray
        result = compute_portfolio_xray(user_id, region=region)
        xray = result.get("xray") if result.get("ok") else None
        if not xray:
            return {"missing_sectors": list(BENCHMARK_SECTORS), "concentration_hhi": 0, "held_symbols": []}

        missing_sectors = xray.get("missing_sectors", [])
        concentration = xray.get("concentration", {})
        # Prefer look-through HHI (ETF decomposition) over raw position HHI
        lt = concentration.get("look_through") or {}
        hhi = lt.get("effective_hhi") or concentration.get("hhi", 0)

        # Underweight sectors (< 3% vs benchmark expectation)
        sector_weights = {s["sector"]: s["weight"] for s in xray.get("sector_weights", [])}
        underweight = [s for s in BENCHMARK_SECTORS
                       if s not in missing_sectors and sector_weights.get(s, 0) < 0.03]

        held_symbols = [s["sector"] for s in xray.get("sector_weights", [])]  # Not right — get actual symbols
        try:
            eng = get_engine()
            with eng.connect() as conn:
                rows = conn.execute(text(
                    "SELECT DISTINCT symbol FROM portfolio_positions "
                    "WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL"
                ), {"uid": user_id}).fetchall()
                held_symbols = [r[0] for r in rows]
        except Exception:
            held_symbols = []

        return {
            "missing_sectors": missing_sectors,
            "underweight_sectors": underweight,
            "concentration_hhi": hhi,
            "held_symbols": held_symbols,
        }
    except Exception as e:
        log.warning("diagnose_portfolio_gaps failed: %s", e)
        return {"missing_sectors": [], "concentration_hhi": 0, "held_symbols": []}


# ── Gap-filling candidate sourcing ────────────────────────────────────────────

def source_gap_filling_candidates(
    gaps: dict, limit: int, region: str = "us"
) -> list[dict]:
    """Source POSITIVE-rated stocks from universe_scores that fill portfolio gaps.

    Uses the quantitative universe scoring engine (2,500 stocks scored without LLM)
    to find high-conviction candidates that address specific portfolio weaknesses:
    missing sectors, underweight sectors, and concentration risk.
    Falls back to screen_results if universe_scores is empty.
    """
    if limit <= 0:
        return []

    candidates: list[dict] = []
    held_set = set(gaps.get("held_symbols", []))

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check if universe_scores has data
            has_scores = False
            try:
                cnt = conn.execute(text(
                    "SELECT COUNT(*) FROM universe_scores WHERE view = 'POSITIVE'"
                )).fetchone()[0]
                has_scores = cnt > 0
            except Exception:
                pass

            if has_scores:
                # ── Primary: use universe_scores (POSITIVE-rated only) ──
                latest_run = conn.execute(text(
                    "SELECT MAX(run_ts) FROM universe_scores"
                )).fetchone()[0]

                # Per missing sector: top POSITIVE stocks by composite score
                for sector in gaps.get("missing_sectors", [])[:8]:
                    rows = conn.execute(text("""
                        SELECT symbol, sector, industry, score_composite, market_cap,
                               upside_pct, conviction
                        FROM universe_scores
                        WHERE sector = :sec AND region = :reg AND run_ts = :rts
                          AND view = 'POSITIVE' AND market_cap > 5000000000
                        ORDER BY score_composite DESC
                        LIMIT :lim
                    """), {"sec": sector, "reg": region, "rts": latest_run,
                           "lim": GAP_PICKS_PER_SECTOR}).fetchall()
                    for r in rows:
                        sym = r[0]
                        if sym not in held_set:
                            candidates.append({
                                "symbol": sym,
                                "sector": r[1],
                                "industry": r[2],
                                "score": float(r[3] or 0),
                                "market_cap": float(r[4] or 0),
                                "upside_pct": float(r[5]) if r[5] else None,
                                "conviction": float(r[6]) if r[6] else None,
                                "slot_type": "opportunity",
                                "gap_reason": f"fills_{sector.lower().replace(' ', '_')}_gap",
                            })

                # Per underweight sector: top 2 POSITIVE stocks
                for sector in gaps.get("underweight_sectors", [])[:5]:
                    rows = conn.execute(text("""
                        SELECT symbol, sector, industry, score_composite, market_cap,
                               upside_pct, conviction
                        FROM universe_scores
                        WHERE sector = :sec AND region = :reg AND run_ts = :rts
                          AND view = 'POSITIVE' AND market_cap > 5000000000
                        ORDER BY score_composite DESC
                        LIMIT 2
                    """), {"sec": sector, "reg": region, "rts": latest_run}).fetchall()
                    for r in rows:
                        sym = r[0]
                        if sym not in held_set:
                            candidates.append({
                                "symbol": sym,
                                "sector": r[1],
                                "industry": r[2],
                                "score": float(r[3] or 0),
                                "market_cap": float(r[4] or 0),
                                "upside_pct": float(r[5]) if r[5] else None,
                                "conviction": float(r[6]) if r[6] else None,
                                "slot_type": "opportunity",
                                "gap_reason": f"underweight_{sector.lower().replace(' ', '_')}",
                            })

                # For high concentration: top POSITIVE diversifiers (large-cap, different sectors)
                if gaps.get("concentration_hhi", 0) > 1500:
                    rows = conn.execute(text("""
                        SELECT symbol, sector, industry, score_composite, market_cap,
                               upside_pct, conviction
                        FROM universe_scores
                        WHERE region = :reg AND run_ts = :rts
                          AND view = 'POSITIVE'
                          AND market_cap > 50000000000
                        ORDER BY score_composite DESC
                        LIMIT :lim
                    """), {"reg": region, "rts": latest_run,
                           "lim": DIVERSIFIER_PICKS * 3}).fetchall()

                    for r in rows:
                        sym = r[0]
                        if sym not in held_set and len([c for c in candidates if c.get("gap_reason", "").startswith("reduces")]) < DIVERSIFIER_PICKS:
                            candidates.append({
                                "symbol": sym,
                                "sector": r[1],
                                "industry": r[2],
                                "score": float(r[3] or 0),
                                "market_cap": float(r[4] or 0),
                                "upside_pct": float(r[5]) if r[5] else None,
                                "conviction": float(r[6]) if r[6] else None,
                                "slot_type": "opportunity",
                                "gap_reason": "reduces_concentration",
                            })
            else:
                # ── Fallback: use screen_results if no universe_scores ──
                for sector in gaps.get("missing_sectors", [])[:8]:
                    rows = conn.execute(text("""
                        SELECT symbol, sector, industry, score_total, market_cap
                        FROM screen_results
                        WHERE sector = :sec AND region = :reg
                          AND score_total IS NOT NULL AND market_cap > 5000000000
                        ORDER BY score_total DESC
                        LIMIT :lim
                    """), {"sec": sector, "reg": region, "lim": GAP_PICKS_PER_SECTOR}).fetchall()
                    for r in rows:
                        sym = r[0]
                        if sym not in held_set:
                            candidates.append({
                                "symbol": sym,
                                "sector": r[1],
                                "industry": r[2],
                                "score": float(r[3] or 0),
                                "market_cap": float(r[4] or 0),
                                "slot_type": "opportunity",
                                "gap_reason": f"fills_{sector.lower().replace(' ', '_')}_gap",
                            })
    except Exception as e:
        log.warning("source_gap_filling_candidates failed: %s", e)

    # Deduplicate
    seen: set[str] = set()
    unique: list[dict] = []
    for c in candidates:
        if c["symbol"] not in seen:
            seen.add(c["symbol"])
            unique.append(c)

    return unique[:limit]


# ── Main entry point ──────────────────────────────────────────────────────────

def compute_user_coverage(user_id: str, region: str = "us") -> dict:
    """Determine which symbols this user gets analyzed.

    Returns:
        {
            "holdings": [{"symbol": ..., "weight": ..., "slot_type": "holding"}, ...],
            "opportunities": [{"symbol": ..., "gap_reason": ..., "slot_type": "opportunity"}, ...],
            "cap": int,
            "used": int,
            "remaining": int,
        }
    """
    cap = get_coverage_cap(user_id)
    holdings = get_user_holdings_by_weight(user_id, region=region)

    # Fill holdings first (up to cap)
    holding_slots = holdings[:cap]
    remaining = max(0, cap - len(holding_slots))

    # Fill opportunities with gap-filling candidates
    opportunity_slots: list[dict] = []
    if remaining > 0:
        gaps = diagnose_portfolio_gaps(user_id, region=region)
        candidates = source_gap_filling_candidates(gaps, remaining, region=region)
        opportunity_slots = candidates[:remaining]

    used = len(holding_slots) + len(opportunity_slots)

    log.info(
        "coverage(%s): cap=%d holdings=%d opportunities=%d used=%d",
        user_id, cap, len(holding_slots), len(opportunity_slots), used,
    )

    # Tier 3: Watchlist symbols get remaining slots after holdings + opportunities
    watchlist_slots: list[dict] = []
    final_remaining = cap - used
    if final_remaining > 0:
        try:
            eng = get_engine()
            with eng.connect() as conn:
                wl_rows = conn.execute(text(
                    "SELECT DISTINCT symbol FROM watchlist "
                    "WHERE user_id = :uid AND symbol IS NOT NULL"
                ), {"uid": user_id}).fetchall()
                filled = {s["symbol"] for s in holding_slots + opportunity_slots}
                for r in wl_rows:
                    if r[0] not in filled and len(watchlist_slots) < final_remaining:
                        watchlist_slots.append({
                            "symbol": r[0],
                            "slot_type": "watchlist",
                        })
        except Exception:
            pass  # watchlist table may not exist

    total_used = len(holding_slots) + len(opportunity_slots) + len(watchlist_slots)

    log.info(
        "coverage(%s): cap=%d holdings=%d opportunities=%d watchlist=%d used=%d",
        user_id, cap, len(holding_slots), len(opportunity_slots), len(watchlist_slots), total_used,
    )

    return {
        "ok": True,
        "holdings": holding_slots,
        "opportunities": opportunity_slots,
        "watchlist": watchlist_slots,
        "cap": cap,
        "used": total_used,
        "remaining": cap - total_used,
        "overflow_holdings": len(holdings) - len(holding_slots) if len(holdings) > cap else 0,
    }


def get_coverage_symbols_for_batch(
    user_id: str, batch_size: int = 30, region: str = "us"
) -> list[dict]:
    """Get the next batch of symbols to analyze, ordered by staleness.

    Rotates through the full coverage universe across multiple runs.
    """
    coverage = compute_user_coverage(user_id, region=region)
    all_symbols = coverage["holdings"] + coverage["opportunities"] + coverage.get("watchlist", [])

    if not all_symbols:
        return []

    # Check last_analyzed_at for each symbol from analyst_research
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for s in all_symbols:
                row = conn.execute(text(
                    "SELECT MAX(run_ts) FROM analyst_research WHERE symbol = :sym"
                ), {"sym": s["symbol"]}).fetchone()
                s["last_analyzed_at"] = row[0] if row and row[0] else None
    except Exception:
        pass

    # Sort by staleness: never-analyzed first, then oldest first
    # Holdings get a staleness boost (analyzed more frequently)
    now = datetime.now(timezone.utc)

    def staleness_key(s: dict) -> float:
        if s.get("last_analyzed_at") is None:
            base = 999999.0  # Never analyzed → highest priority
        else:
            age = (now - s["last_analyzed_at"]).total_seconds() / 3600.0
            base = age

        # Holdings get 2x staleness weight (refreshed more often)
        if s.get("slot_type") == "holding":
            base *= 2.0
            # Higher-weight holdings get even more priority
            base *= (1.0 + s.get("weight", 0) * 5.0)

        return base

    all_symbols.sort(key=staleness_key, reverse=True)

    return all_symbols[:batch_size]
