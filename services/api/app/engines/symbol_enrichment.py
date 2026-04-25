"""
Centralized symbol enrichment — single source of truth for per-symbol metadata.

Replaces ad-hoc fallback chains scattered across portfolio_xray.py,
portfolio_rebalance.py, factor_exposure.py, portfolio_overlap.py, and
market_context.py.  Every consumer calls `get_enriched_symbols()` instead
of doing its own LEFT JOIN / fallback queries.

Per-field priority (first non-None wins):
  1. screen_results — broadest coverage for discovery universe
  2. analyst_rankings.checklist_json.valuation_metrics + price_snapshot
  3. etf_reference — ETF-specific (asset_class, expense_ratio, sector)
  4. Static maps — GICS sector overrides, constituent sectors

Tier-agnostic: no billing checks.  Works for any symbol regardless of
whether it's held, researched, watched, or just discovered.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ── Canonical enrichment fields ──────────────────────────────────────────────
# Phase 7.47 — added fcf_yield, earnings_yield, fwd_eps_growth. These were
# being parsed out of analyst_rankings.checklist_json (line ~276) but never
# made it into the merged output because the merger at _fetch_and_merge only
# iterates ENRICHMENT_FIELDS. The silent drop meant downstream consumers
# (factor_exposure Value composite, portfolio analytics) couldn't see FCF
# yield even when the data was present, leaving the Value factor stuck on
# single-axis P/E.
ENRICHMENT_FIELDS = (
    # Identification
    "sector", "industry", "country", "asset_class",
    # Valuation
    "pe_fwd", "ps_fwd", "ev_ebitda", "market_cap", "price",
    "fcf_yield", "earnings_yield",
    # Quality / Income
    "roe", "ebitda_margin", "div_yield", "expense_ratio",
    # Growth
    "rev_cagr_3y", "fwd_eps_growth",
    # Technicals
    "mom_12m", "vol_1y", "drawdown_1y", "beta",
    # Factor scores
    "score_value", "score_growth", "score_quality", "score_momentum", "score_risk",
)

# ── Cache ────────────────────────────────────────────────────────────────────
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL = 120  # seconds, matches portfolio_xray / portfolio_rebalance


def _cache_get(key: str) -> dict[str, Any] | None:
    entry = _CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < _CACHE_TTL:
        return entry[1]
    return None


def _cache_set(key: str, value: dict[str, Any]) -> None:
    _CACHE[key] = (time.monotonic(), value)


def invalidate_enrichment_cache(symbols: list[str] | None = None, region: str = "us") -> None:
    """Clear cache for specific symbols or everything."""
    if symbols:
        for sym in symbols:
            _CACHE.pop(f"{region}:{sym.upper().strip()}", None)
    else:
        _CACHE.clear()


# ── Public API ───────────────────────────────────────────────────────────────

def get_enriched_symbols(
    symbols: list[str],
    region: str = "us",
    skip_cache: bool = False,
) -> dict[str, dict[str, Any]]:
    """
    Return canonical per-symbol enrichment data from best available source.

    Batch-friendly: one call with N symbols issues ≤3 DB queries (screen_results,
    analyst_rankings, etf_reference), merges per-field by priority, and caches
    per-symbol for 120s.

    Never raises.  Returns ``{}`` for unknown symbols.
    """
    if not symbols:
        return {}

    # Normalise
    norm = list(dict.fromkeys(s.upper().strip() for s in symbols if s))
    if not norm:
        return {}

    # Partition into cache hits / misses
    result: dict[str, dict[str, Any]] = {}
    misses: list[str] = []
    if skip_cache:
        misses = norm
    else:
        for sym in norm:
            cached = _cache_get(f"{region}:{sym}")
            if cached is not None:
                result[sym] = cached
            else:
                misses.append(sym)

    if misses:
        fresh = _fetch_and_merge(misses, region)
        for sym, data in fresh.items():
            _cache_set(f"{region}:{sym}", data)
            result[sym] = data

    return result


# ── Internal: fetch & merge ──────────────────────────────────────────────────

def _fetch_and_merge(symbols: list[str], region: str) -> dict[str, dict[str, Any]]:
    """Batch-fetch all sources, merge per-field by priority."""
    result: dict[str, dict[str, Any]] = {sym: {} for sym in symbols}

    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
    except Exception as e:
        log.warning("symbol_enrichment: get_engine failed: %s", e)
        return result

    # Fetch each source (each wrapped in try/except — failure means source skipped)
    sr_map = _batch_screen_results(eng, symbols, region, is_pg)
    ar_map = _batch_analyst_rankings(eng, symbols, is_pg)
    etf_map = _batch_etf_reference(eng, symbols, is_pg)

    # Merge per-field with priority: screen_results > analyst_rankings > etf_reference > static
    for sym in symbols:
        merged: dict[str, Any] = {}
        sr = sr_map.get(sym, {})
        ar = ar_map.get(sym, {})
        etf = etf_map.get(sym, {})

        for field in ENRICHMENT_FIELDS:
            # First non-None wins
            val = sr.get(field)
            if val is None:
                val = ar.get(field)
            if val is None:
                val = etf.get(field)
            if val is None:
                val = _static_lookup(sym, field)
            if val is not None:
                merged[field] = val

        # GICS sector override (takes precedence over all sources)
        try:
            from ..data.sector_overrides import apply_sector_override
            ov_sector, ov_industry = apply_sector_override(
                sym, merged.get("sector"), merged.get("industry")
            )
            merged["sector"] = ov_sector
            if ov_industry:
                merged["industry"] = ov_industry
        except Exception:
            pass

        # Country fallback for international symbols
        if not merged.get("country"):
            try:
                from ..data.exchange_registry import is_international, get_country_for_symbol
                if is_international(sym):
                    merged["country"] = get_country_for_symbol(sym)
            except Exception:
                pass

        result[sym] = merged

    return result


# ── Source 1: screen_results ─────────────────────────────────────────────────

def _batch_screen_results(
    eng, symbols: list[str], region: str, is_pg: bool,
) -> dict[str, dict[str, Any]]:
    """Fetch enrichment fields from screen_results (discovery universe)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        with eng.connect() as conn:
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol)
                        symbol, sector, industry, country,
                        pe_fwd, ps_fwd, ev_ebitda, market_cap, price,
                        roe, ebitda_margin, div_yield,
                        rev_cagr_3y, mom_12m, vol_1y, drawdown_1y,
                        score_value, score_growth, score_quality,
                        score_momentum, score_risk
                    FROM screen_results
                    WHERE symbol = ANY(:syms) AND region = :reg
                    ORDER BY symbol, run_ts DESC
                """), {"syms": symbols, "reg": region}).mappings().all()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(symbols)))
                params: dict[str, Any] = {f"s{i}": s for i, s in enumerate(symbols)}
                params["reg"] = region
                rows = conn.execute(text(
                    f"SELECT symbol, sector, industry, country, "
                    f"pe_fwd, ps_fwd, ev_ebitda, market_cap, price, "
                    f"roe, ebitda_margin, div_yield, "
                    f"rev_cagr_3y, mom_12m, vol_1y, drawdown_1y, "
                    f"score_value, score_growth, score_quality, "
                    f"score_momentum, score_risk "
                    f"FROM screen_results "
                    f"WHERE symbol IN ({ph}) AND region = :reg "
                    f"GROUP BY symbol HAVING run_ts = MAX(run_ts)"
                ), params).mappings().all()

            for r in rows:
                sym = str(r.get("symbol") or "").upper()
                if sym:
                    d: dict[str, Any] = {}
                    for field in ENRICHMENT_FIELDS:
                        v = r.get(field)
                        if v is not None:
                            d[field] = v
                    out[sym] = d
    except Exception as e:
        log.warning("symbol_enrichment: screen_results batch failed: %s", e)
    return out


# ── Source 2: analyst_rankings ───────────────────────────────────────────────

def _batch_analyst_rankings(
    eng, symbols: list[str], is_pg: bool,
) -> dict[str, dict[str, Any]]:
    """Fetch enrichment from analyst_rankings checklist_json + price_snapshot."""
    out: dict[str, dict[str, Any]] = {}
    try:
        with eng.connect() as conn:
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol)
                        symbol, checklist_json, price_snapshot
                    FROM analyst_rankings
                    WHERE symbol = ANY(:syms)
                    ORDER BY symbol, run_ts DESC
                """), {"syms": symbols}).mappings().all()
            else:
                ph = ", ".join(f":a{i}" for i in range(len(symbols)))
                params = {f"a{i}": s for i, s in enumerate(symbols)}
                rows = conn.execute(text(
                    f"SELECT symbol, checklist_json, price_snapshot "
                    f"FROM analyst_rankings "
                    f"WHERE symbol IN ({ph}) "
                    f"GROUP BY symbol HAVING run_ts = MAX(run_ts)"
                ), params).mappings().all()

            for r in rows:
                sym = str(r.get("symbol") or "").upper()
                if not sym:
                    continue
                d: dict[str, Any] = {}

                # Parse checklist_json → valuation_metrics
                cj = r.get("checklist_json")
                if isinstance(cj, str):
                    try:
                        cj = json.loads(cj)
                    except Exception:
                        cj = {}
                if isinstance(cj, dict):
                    vm = cj.get("valuation_metrics") or {}
                    if isinstance(vm, dict):
                        for field in ("pe_fwd", "ps_fwd", "ev_ebitda", "rev_cagr_3y",
                                      "fwd_eps_growth", "earnings_yield", "fcf_yield",
                                      "vol_1y", "market_cap", "price", "roe",
                                      "ebitda_margin", "beta"):
                            v = vm.get(field)
                            if v is not None:
                                d[field] = v

                # Parse price_snapshot
                ps = r.get("price_snapshot")
                if isinstance(ps, str):
                    try:
                        ps = json.loads(ps)
                    except Exception:
                        ps = {}
                if isinstance(ps, dict):
                    if not d.get("price") and ps.get("price") is not None:
                        d["price"] = ps["price"]
                    if not d.get("market_cap") and ps.get("market_cap") is not None:
                        d["market_cap"] = ps["market_cap"]
                    # div_yield: analyst stores as percentage (0.55 = 0.55%)
                    # or FMP lastDiv (dollar amount).  Convert to fraction.
                    if ps.get("div_yield") is not None:
                        try:
                            dy = float(ps["div_yield"])
                            # Values > 20 are likely dollar amounts, not percentages
                            if 0 < dy <= 20:
                                d["div_yield"] = dy / 100.0
                        except (ValueError, TypeError):
                            pass

                if d:
                    out[sym] = d
    except Exception as e:
        log.warning("symbol_enrichment: analyst_rankings batch failed: %s", e)
    return out


# ── Source 3: etf_reference ──────────────────────────────────────────────────

def _batch_etf_reference(
    eng, symbols: list[str], is_pg: bool,
) -> dict[str, dict[str, Any]]:
    """Fetch enrichment from etf_reference (ETFs only)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        with eng.connect() as conn:
            # Check table exists
            try:
                conn.execute(text("SELECT 1 FROM etf_reference LIMIT 0"))
            except Exception:
                return out

            if is_pg:
                rows = conn.execute(text("""
                    SELECT symbol, sector, industry, country,
                           asset_class, dividend_yield, expense_ratio,
                           aum, price
                    FROM etf_reference
                    WHERE symbol = ANY(:syms)
                """), {"syms": symbols}).mappings().all()
            else:
                ph = ", ".join(f":e{i}" for i in range(len(symbols)))
                params = {f"e{i}": s for i, s in enumerate(symbols)}
                rows = conn.execute(text(
                    f"SELECT symbol, sector, industry, country, "
                    f"asset_class, dividend_yield, expense_ratio, "
                    f"aum, price "
                    f"FROM etf_reference "
                    f"WHERE symbol IN ({ph})"
                ), params).mappings().all()

            for r in rows:
                sym = str(r.get("symbol") or "").upper()
                if not sym:
                    continue
                d: dict[str, Any] = {}
                if r.get("sector"):
                    d["sector"] = r["sector"]
                if r.get("industry"):
                    d["industry"] = r["industry"]
                if r.get("country"):
                    d["country"] = r["country"]
                if r.get("asset_class"):
                    d["asset_class"] = r["asset_class"]
                if r.get("expense_ratio") is not None:
                    d["expense_ratio"] = r["expense_ratio"]
                if r.get("price") is not None:
                    d["price"] = r["price"]
                # aum → market_cap
                if r.get("aum") is not None:
                    d["market_cap"] = r["aum"]
                # dividend_yield stored as percentage (1.3 = 1.3%) → fraction
                if r.get("dividend_yield") is not None:
                    try:
                        dy = float(r["dividend_yield"])
                        d["div_yield"] = dy / 100.0
                    except (ValueError, TypeError):
                        pass
                if d:
                    out[sym] = d
    except Exception as e:
        log.warning("symbol_enrichment: etf_reference batch failed: %s", e)
    return out


# ── Source 4: static lookups ─────────────────────────────────────────────────

def _static_lookup(sym: str, field: str) -> Any | None:
    """Last-resort static data for sector only."""
    if field != "sector":
        return None
    try:
        from ..data.sector_overrides import SP500_GICS
        gics = SP500_GICS.get(sym)
        if gics:
            return gics.get("sector")
    except Exception:
        pass
    try:
        from .portfolio_overlap import _CONSTITUENT_SECTORS
        return _CONSTITUENT_SECTORS.get(sym)
    except Exception:
        pass
    return None
