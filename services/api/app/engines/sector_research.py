"""Sector research assembler — combines sector_strategy, macro_regime,
market_breadth, industry_outlook, and portfolio_xray into a single
payload for the frontend sector scorecard.

No computation — just reads and joins existing data sources.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .expectations import read_pref

log = logging.getLogger(__name__)

# GICS sectors in canonical order (Taxonomy B — used by screen_results,
# sector_overrides, and all frontend components).
GICS_SECTORS = [
    "Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
    "Communication Services", "Industrials", "Consumer Defensive",
    "Energy", "Utilities", "Real Estate", "Basic Materials",
]

# Taxonomy A (sector_strategy, sp500_sector_weights) → Taxonomy B mapping.
# 5 of 11 match exactly; these 6 differ.
_SECTOR_NORMALIZE: dict[str, str] = {
    "Information Technology": "Technology",
    "Health Care": "Healthcare",
    "Financials": "Financial Services",
    "Consumer Discretionary": "Consumer Cyclical",
    "Consumer Staples": "Consumer Defensive",
    "Materials": "Basic Materials",
}


def _normalize_sector(name: str) -> str:
    return _SECTOR_NORMALIZE.get(name, name)


def build_sector_research(user_id: str | None = None) -> dict[str, Any]:
    """Assemble the sector research payload.

    Returns::

        {
            "ok": True,
            "regime": { "regime": "late_cycle", "recession_prob": 0.25, ... },
            "sectors": [
                {
                    "sector": "Technology",
                    "composite_score": 0.42,
                    "recommendation": "overweight",
                    "macro_fit": 0.3, "cycle_fit": 0.5, "industry_fit": 0.45,
                    "market_implied_view": "...",
                    "priced_in_summary": "...",
                    "confidence": 0.7,
                    "rotation": { "rank": 1, "median_mom_12m": 0.15, "pct_positive": 72.0, "status": "leading" },
                    "portfolio_weight": 0.31,
                    "benchmark_weight": 0.31,
                    "delta": 0.0,
                    "industries": [ { "industry": "Software", "demand_growth_3y": 0.12, ... } ],
                },
                ...
            ],
        }
    """
    eng = get_engine()
    result: dict[str, Any] = {"ok": True}

    with eng.connect() as conn:
        # 1. Macro regime
        result["regime"] = _get_regime(conn)

        # 2. Sector strategy scores + narratives
        strategy_map = _get_sector_strategies(conn)

        # 3. Sector rotation (momentum breadth)
        rotation_map = _get_rotation(conn)

        # 4. Industry outlook
        industry_map = _get_industries(conn)

        # 5. Sector valuation aggregates from screen_results
        valuation_map = _get_sector_valuations(conn)

        # 6. Earnings revision breadth
        revision_map = _get_revision_breadth(conn)

        # 7. Portfolio sector weights (if user_id provided)
        portfolio_map, benchmark_map = _get_portfolio_sectors(conn, user_id)

    # Assemble per-sector rows
    sectors = []
    for sector in GICS_SECTORS:
        strat = strategy_map.get(sector, {})
        rot = rotation_map.get(sector)
        vals = valuation_map.get(sector)
        revs = revision_map.get(sector)
        industries = industry_map.get(sector, [])
        pw = portfolio_map.get(sector, 0.0)
        bw = benchmark_map.get(sector, 0.0)

        sectors.append({
            "sector": sector,
            "composite_score": strat.get("composite_score"),
            "recommendation": strat.get("recommendation"),
            "macro_fit": strat.get("macro_fit_score"),
            "cycle_fit": strat.get("cycle_fit_score"),
            "industry_fit": strat.get("industry_aggregate_score"),
            "market_implied_view": strat.get("market_implied_view"),
            "priced_in_summary": strat.get("priced_in_summary"),
            "confidence": strat.get("confidence"),
            "as_of_date": str(strat.get("as_of_date", "")) if strat.get("as_of_date") else None,
            "rotation": rot,
            "valuations": vals,
            "revision_breadth": revs,
            "portfolio_weight": round(pw, 4) if pw else None,
            "benchmark_weight": round(bw, 4) if bw else None,
            "delta": round(pw - bw, 4) if pw is not None and bw is not None else None,
            "industries": industries,
        })

    # Sort by composite_score descending (strongest first)
    sectors.sort(key=lambda s: s.get("composite_score") or -999, reverse=True)
    result["sectors"] = sectors
    return result


def get_sector_detail(sector: str, user_id: str | None = None) -> dict[str, Any]:
    """Deep data for a single sector — used by the sector detail page.

    Returns everything from the scorecard row PLUS:
    - top_companies: top 8 stocks ranked by screener score
    - all_sector_valuations: P/E for every sector (for comparison chart)
    - portfolio_holdings: user's holdings in this sector
    """
    # Get the full scorecard first
    full = build_sector_research(user_id=user_id)
    sector_row = next((s for s in full.get("sectors", []) if s["sector"] == sector), None)
    if not sector_row:
        return {"ok": False, "error": f"Sector '{sector}' not found"}

    eng = get_engine()
    with eng.connect() as conn:
        top_companies = _get_top_companies(conn, sector)
        portfolio_holdings = _get_portfolio_holdings_in_sector(conn, sector, user_id) if user_id else []

    # All sectors' valuations for comparison chart
    all_valuations = [
        {"sector": s["sector"], "median_pe": (s.get("valuations") or {}).get("median_pe"),
         "median_ev_ebitda": (s.get("valuations") or {}).get("median_ev_ebitda")}
        for s in full.get("sectors", [])
        if (s.get("valuations") or {}).get("median_pe") is not None
    ]

    return {
        "ok": True,
        "regime": full.get("regime"),
        "sector": sector_row,
        "top_companies": top_companies,
        "portfolio_holdings": portfolio_holdings,
        "all_sector_valuations": all_valuations,
    }


def _get_top_companies(conn, sector: str, limit: int = 8) -> list[dict]:
    """Top stocks in a sector from screen_results, enriched with verdicts."""
    try:
        rows = conn.execute(text("""
            SELECT sr.symbol, sr.pe_fwd, sr.ev_ebitda, sr.mom_12m,
                   sr.score_total, sr.score_quality, sr.score_value, sr.score_momentum,
                   sr.market_cap
            FROM screen_results sr
            WHERE sr.run_ts = (SELECT MAX(run_ts) FROM screen_results)
              AND sr.sector = :sector
              AND sr.score_total IS NOT NULL
            ORDER BY sr.score_total DESC
            LIMIT :lim
        """), {"sector": sector, "lim": limit}).fetchall()

        # Enrich with verdicts from analyst_research (separate query)
        symbols = [r[0] for r in rows]
        verdict_map: dict[str, tuple] = {}
        if symbols:
            try:
                placeholders = ",".join(f":s{i}" for i in range(len(symbols)))
                params = {f"s{i}": s for i, s in enumerate(symbols)}
                vrows = conn.execute(text(f"""
                    SELECT DISTINCT ON (symbol) symbol, analyst_view, conviction
                    FROM analyst_research
                    WHERE symbol IN ({placeholders}) AND {read_pref.mv_filter()}
                    ORDER BY symbol, {read_pref.mv_prefer_order()}run_ts DESC
                """), params).fetchall()
                for vr in vrows:
                    verdict_map[vr[0]] = (vr[1], vr[2])
            except Exception:
                pass  # Verdicts are optional enrichment

        return [
            {
                "symbol": r[0],
                "pe_fwd": round(float(r[1]), 1) if r[1] else None,
                "ev_ebitda": round(float(r[2]), 1) if r[2] else None,
                "mom_12m": round(float(r[3]), 3) if r[3] else None,
                "score_total": round(float(r[4]), 1) if r[4] else None,
                "score_quality": round(float(r[5]), 1) if r[5] else None,
                "score_value": round(float(r[6]), 1) if r[6] else None,
                "score_momentum": round(float(r[7]), 1) if r[7] else None,
                "market_cap": float(r[8]) if r[8] else None,
                "verdict": verdict_map.get(r[0], (None, None))[0],
                "conviction": int(verdict_map.get(r[0], (None, None))[1]) if verdict_map.get(r[0], (None, None))[1] else None,
            }
            for r in rows
        ]
    except Exception as e:
        log.warning("sector_research: top companies failed for %s: %s", sector, e)
        return []


def _get_portfolio_holdings_in_sector(conn, sector: str, user_id: str) -> list[dict]:
    """User's portfolio holdings in a specific sector."""
    try:
        rows = conn.execute(text("""
            SELECT pp.symbol, pp.qty, pp.mkt_value, pp.current_weight,
                   cp.name
            FROM portfolio_positions pp
            JOIN company_profiles cp ON pp.symbol = cp.symbol
            WHERE pp.user_id = :uid AND cp.sector = :sector
            ORDER BY pp.mkt_value DESC NULLS LAST
        """), {"uid": user_id, "sector": sector}).fetchall()
        return [
            {
                "symbol": r[0],
                "qty": float(r[1]) if r[1] else None,
                "mkt_value": float(r[2]) if r[2] else None,
                "weight": float(r[3]) if r[3] else None,
                "name": r[4],
            }
            for r in rows
        ]
    except Exception as e:
        log.warning("sector_research: portfolio holdings failed for %s: %s", sector, e)
        return []


def _get_regime(conn) -> dict | None:
    try:
        from .macro_regime import get_latest_regime
        return get_latest_regime(conn)
    except Exception as e:
        log.warning("sector_research: regime fetch failed: %s", e)
        return None


def _get_sector_valuations(conn) -> dict[str, dict]:
    """Aggregate valuation metrics per sector from the latest screener run."""
    out: dict[str, dict] = {}
    try:
        # SQLite doesn't have PERCENTILE_CONT — fall back to AVG
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            agg = "AVG(pe_fwd)"
            agg2 = "AVG(ev_ebitda)"
            agg3 = "AVG(div_yield)"
        else:
            agg = "PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY pe_fwd)"
            agg2 = "PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ev_ebitda)"
            agg3 = "PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY div_yield)"

        rows = conn.execute(text(f"""
            SELECT sector,
                   {agg} AS median_pe,
                   {agg2} AS median_ev_ebitda,
                   {agg3} AS median_div_yield,
                   AVG(mom_12m) AS avg_mom_12m,
                   COUNT(*) AS universe_size
            FROM screen_results
            WHERE run_ts = (SELECT MAX(run_ts) FROM screen_results)
              AND pe_fwd IS NOT NULL AND pe_fwd > 0 AND pe_fwd < 200
            GROUP BY sector
        """)).fetchall()

        # Market-wide median P/E for relative context
        mkt_row = conn.execute(text(f"""
            SELECT {agg} AS mkt_pe FROM screen_results
            WHERE run_ts = (SELECT MAX(run_ts) FROM screen_results)
              AND pe_fwd IS NOT NULL AND pe_fwd > 0 AND pe_fwd < 200
        """)).fetchone()
        market_pe = round(float(mkt_row[0]), 1) if mkt_row and mkt_row[0] else None

        for r in rows:
            sector = _normalize_sector(r[0]) if r[0] else r[0]
            pe_val = round(float(r[1]), 1) if r[1] is not None else None
            # Relative valuation label
            val_label = None
            if pe_val and market_pe:
                ratio = pe_val / market_pe
                val_label = "cheap" if ratio < 0.8 else "expensive" if ratio > 1.2 else "fair"
            out[sector] = {
                "median_pe": pe_val,
                "median_ev_ebitda": round(float(r[2]), 1) if r[2] is not None else None,
                "median_div_yield": round(float(r[3]), 2) if r[3] is not None else None,
                "avg_mom_12m": round(float(r[4]), 3) if r[4] is not None else None,
                "universe_size": int(r[5]) if r[5] else 0,
                "market_median_pe": market_pe,
                "valuation_label": val_label,
            }
    except Exception as e:
        log.warning("sector_research: valuation fetch failed: %s", e)
    return out


def _get_revision_breadth(conn) -> dict[str, dict]:
    """Earnings revision breadth per sector."""
    try:
        from .revision_breadth import compute_revision_breadth
        return compute_revision_breadth(conn)
    except Exception as e:
        log.warning("sector_research: revision breadth failed: %s", e)
        return {}


def _get_sector_strategies(conn) -> dict[str, dict]:
    """Latest sector_strategy row per sector."""
    out: dict[str, dict] = {}
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            q = """
                SELECT sector, as_of_date, composite_score, macro_fit_score,
                       cycle_fit_score, industry_aggregate_score, recommendation,
                       market_implied_view, priced_in_summary, confidence
                FROM sector_strategy s1
                WHERE as_of_date = (SELECT MAX(as_of_date) FROM sector_strategy s2 WHERE s2.sector = s1.sector)
            """
        else:
            q = """
                SELECT DISTINCT ON (sector)
                    sector, as_of_date, composite_score, macro_fit_score,
                    cycle_fit_score, industry_aggregate_score, recommendation,
                    market_implied_view, priced_in_summary, confidence
                FROM sector_strategy
                ORDER BY sector, as_of_date DESC
            """
        rows = conn.execute(text(q)).fetchall()
        for r in rows:
            out[_normalize_sector(r[0])] = {
                "as_of_date": r[1],
                "composite_score": float(r[2]) if r[2] is not None else None,
                "macro_fit_score": float(r[3]) if r[3] is not None else None,
                "cycle_fit_score": float(r[4]) if r[4] is not None else None,
                "industry_aggregate_score": float(r[5]) if r[5] is not None else None,
                "recommendation": r[6],
                "market_implied_view": r[7],
                "priced_in_summary": r[8],
                "confidence": float(r[9]) if r[9] is not None else None,
            }
    except Exception as e:
        log.warning("sector_research: strategy fetch failed: %s", e)
    return out


def _get_rotation(conn) -> dict[str, dict]:
    """Sector rotation ranking from market_breadth."""
    out: dict[str, dict] = {}
    try:
        from .market_breadth import compute_sector_rotation
        rot = compute_sector_rotation(conn)
        if rot.get("available"):
            # leading/lagging can be list of strings or list of dicts
            leading_raw = rot.get("leading", [])
            lagging_raw = rot.get("lagging", [])
            leading_names = {(x.get("sector") if isinstance(x, dict) else x) for x in leading_raw}
            lagging_names = {(x.get("sector") if isinstance(x, dict) else x) for x in lagging_raw}
            for i, s in enumerate(rot.get("sectors", [])):
                sector = s.get("sector", "") if isinstance(s, dict) else str(s)
                status = "leading" if sector in leading_names else \
                         "lagging" if sector in lagging_names else None
                mom = s.get("median_mom_12m") if isinstance(s, dict) else None
                pct = s.get("pct_positive_mom_12m") if isinstance(s, dict) else None
                out[_normalize_sector(sector)] = {
                    "rank": i + 1,
                    "median_mom_12m": float(mom) if mom is not None else None,
                    "pct_positive": float(pct) if pct is not None else None,
                    "status": status,
                }
    except Exception as e:
        log.warning("sector_research: rotation fetch failed: %s", e)
    return out


def _get_industries(conn) -> dict[str, list[dict]]:
    """Latest industry_outlook rows grouped by parent sector."""
    out: dict[str, list[dict]] = {}
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            q = """
                SELECT industry, as_of_date, demand_growth_3y,
                    regulatory_pressure, confidence_score,
                    catalysts_json, risks_json
                FROM industry_outlook i1
                WHERE as_of_date = (SELECT MAX(as_of_date) FROM industry_outlook i2 WHERE i2.industry = i1.industry)
            """
        else:
            q = """
                SELECT DISTINCT ON (industry)
                    industry, as_of_date, demand_growth_3y,
                    regulatory_pressure, confidence_score,
                    catalysts_json, risks_json
                FROM industry_outlook
                ORDER BY industry, as_of_date DESC
            """
        rows = conn.execute(text(q)).fetchall()
        for r in rows:
            industry = r[0]
            sector = _industry_to_sector(industry)
            if not sector:
                continue
            entry = {
                "industry": industry,
                "demand_growth_3y": float(r[2]) if r[2] is not None else None,
                "regulatory_pressure": r[3],
                "confidence": float(r[4]) if r[4] is not None else None,
                "catalysts": r[5] if isinstance(r[5], list) else [],
                "risks": r[6] if isinstance(r[6], list) else [],
            }
            out.setdefault(sector, []).append(entry)
    except Exception as e:
        log.warning("sector_research: industry fetch failed: %s", e)
    return out


def _get_portfolio_sectors(conn, user_id: str | None) -> tuple[dict[str, float], dict[str, float]]:
    """Portfolio sector weights and S&P 500 benchmark weights."""
    benchmark: dict[str, float] = {}
    portfolio: dict[str, float] = {}

    # Benchmark (static S&P 500 weights) — normalize from Taxonomy A
    try:
        from ..data.sp500_sector_weights import SP500_SECTOR_WEIGHTS
        for k, v in SP500_SECTOR_WEIGHTS.items():
            benchmark[_normalize_sector(k)] = v
    except Exception:
        pass

    if not user_id:
        return portfolio, benchmark

    # Portfolio weights from xray
    try:
        from .portfolio_xray import compute_portfolio_xray
        xray = compute_portfolio_xray(user_id)
        if xray and "sector_details" in xray:
            for sec_name, sec_data in xray["sector_details"].items():
                w = sec_data.get("weight_pct", 0)
                if isinstance(w, (int, float)):
                    portfolio[sec_name] = w / 100.0 if w > 1 else w
    except Exception as e:
        log.warning("sector_research: portfolio xray failed: %s", e)

    return portfolio, benchmark


# Industry → sector mapping (simplified; covers ~30 GICS industry groups)
_INDUSTRY_SECTOR_MAP = {
    "software": "Technology", "semiconductors": "Technology",
    "it services": "Technology", "technology hardware": "Technology",
    "electronic equipment": "Technology",
    "pharmaceuticals": "Healthcare", "biotechnology": "Healthcare",
    "health care equipment": "Healthcare", "health care providers": "Healthcare",
    "life sciences": "Healthcare",
    "banks": "Financial Services", "insurance": "Financial Services",
    "capital markets": "Financial Services", "diversified financials": "Financial Services",
    "consumer finance": "Financial Services",
    "retailing": "Consumer Cyclical", "automobiles": "Consumer Cyclical",
    "consumer durables": "Consumer Cyclical", "hotels restaurants": "Consumer Cyclical",
    "textiles apparel": "Consumer Cyclical",
    "media": "Communication Services", "telecom": "Communication Services",
    "interactive media": "Communication Services", "entertainment": "Communication Services",
    "capital goods": "Industrials", "transportation": "Industrials",
    "commercial services": "Industrials", "aerospace defense": "Industrials",
    "food beverage": "Consumer Defensive", "household products": "Consumer Defensive",
    "food staples retailing": "Consumer Defensive", "tobacco": "Consumer Defensive",
    "energy": "Energy", "oil gas": "Energy",
    "utilities": "Utilities", "electric utilities": "Utilities",
    "real estate": "Real Estate", "reits": "Real Estate",
    "materials": "Basic Materials", "chemicals": "Basic Materials",
    "metals mining": "Basic Materials", "containers packaging": "Basic Materials",
}


def _industry_to_sector(industry: str) -> str | None:
    """Best-effort map from industry name to GICS sector."""
    low = (industry or "").lower().strip()
    if low in _INDUSTRY_SECTOR_MAP:
        return _INDUSTRY_SECTOR_MAP[low]
    # Fuzzy: check if any key is a substring
    for key, sector in _INDUSTRY_SECTOR_MAP.items():
        if key in low or low in key:
            return sector
    return None
