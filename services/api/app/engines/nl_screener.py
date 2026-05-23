"""
Natural Language Stock Screener.

Translates natural language investment criteria into database queries.
"Find high-growth tech stocks with PE under 25" → SQL against screen_results → ranked results.

This is the Bloomberg BQL equivalent — but in plain English.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

NL_SCREENER_ENABLED = os.getenv("NL_SCREENER_ENABLED", "1").lower() in ("1", "true", "yes")
NL_SCREENER_MAX_RESULTS = int(os.getenv("NL_SCREENER_MAX_RESULTS", "20"))

# ETF keywords for query routing
ETF_KEYWORDS = {"etf", "etfs", "fund", "funds", "index fund", "index funds",
                "bond fund", "bond etf", "bond etfs", "equity etf",
                "fixed income", "broad market"}

# Available columns in etf_screen_results for ETF screening
ETF_AVAILABLE_FIELDS = {
    "asset_class": {"type": "text", "description": "Asset class (equity, fixed_income, alternatives)"},
    "category": {"type": "text", "description": "ETF category"},
    "expense_ratio": {"type": "numeric", "description": "Annual expense ratio (decimal)"},
    "dividend_yield": {"type": "numeric", "description": "Dividend yield (decimal)"},
    "aum": {"type": "numeric", "description": "Assets under management in USD"},
    "etf_score": {"type": "numeric", "description": "Composite ETF score (0-100)"},
    "return_1y": {"type": "numeric", "description": "1-year total return"},
    "risk_level": {"type": "text", "description": "Risk classification"},
    "sector": {"type": "text", "description": "Primary sector focus"},
    "sharpe_ratio": {"type": "numeric", "description": "Sharpe ratio"},
    "holdings_count": {"type": "numeric", "description": "Number of holdings"},
    "etf_rating": {"type": "text", "description": "Rating: Strong, Good, Average, Weak"},
}

# Available columns in screen_results for filtering
AVAILABLE_FIELDS = {
    "sector": {"type": "text", "description": "GICS sector (e.g., Technology, Healthcare)"},
    "industry": {"type": "text", "description": "GICS industry (e.g., Software - Application)"},
    "market_cap": {"type": "numeric", "description": "Market capitalization in USD"},
    "pe_fwd": {"type": "numeric", "description": "Forward P/E ratio"},
    "ps_fwd": {"type": "numeric", "description": "Price/Sales ratio"},
    "ev_ebitda": {"type": "numeric", "description": "EV/EBITDA ratio"},
    "price": {"type": "numeric", "description": "Current stock price"},
    "div_yield": {"type": "numeric", "description": "Dividend yield (decimal, e.g., 0.03 = 3%)"},
    "score_growth": {"type": "numeric", "description": "Growth factor score (0-1)"},
    "score_value": {"type": "numeric", "description": "Value factor score (0-1)"},
    "score_quality": {"type": "numeric", "description": "Quality factor score (0-1)"},
    "score_momentum": {"type": "numeric", "description": "Momentum factor score (0-1)"},
    "vol_1y": {"type": "numeric", "description": "1-year volatility (decimal, e.g., 0.30 = 30%)"},
    "peg": {"type": "numeric", "description": "PEG ratio (forward P/E ÷ forward EPS growth %)"},
    "eps_growth": {"type": "numeric", "description": "Forward EPS growth (decimal, e.g., 0.15 = 15%; revenue-CAGR fallback)"},
    "roe": {"type": "numeric", "description": "Return on equity (percent, e.g., 18 = 18%)"},
}


def _is_etf_query(query: str) -> bool:
    """Detect whether a query is asking about ETFs."""
    lower = query.lower()
    return any(kw in lower for kw in ETF_KEYWORDS)


def _jsonable_row(d: dict[str, Any]) -> dict[str, Any]:
    """Convert DB row values to JSON-clean primitives. Numeric columns come
    back as Decimal; without this the SSE json-serializer stringifies them
    (default=str), and the frontend then calls .toFixed() on a string →
    TypeError → chat error-boundary crash. Emit real floats instead."""
    from decimal import Decimal
    out: dict[str, Any] = {}
    for k, v in d.items():
        out[k] = float(v) if isinstance(v, Decimal) else v
    return out


def run_nl_screen(query: str, max_results: int = NL_SCREENER_MAX_RESULTS) -> dict[str, Any]:
    """
    Parse a natural language screening query and return matching stocks or ETFs.

    Routes to ETF screener if ETF keywords detected.
    Uses rule-based parsing (fast, no LLM call) for common patterns.
    """
    if not NL_SCREENER_ENABLED:
        return {"ok": False, "error": "NL screener disabled"}

    # Route ETF queries to ETF screener
    if _is_etf_query(query):
        return _run_etf_screen(query, max_results)

    try:
        # Step 1: Parse NL into structured filters
        filters = _parse_nl_to_filters(query)

        if not filters:
            return {"ok": False, "error": "Could not parse screening criteria", "query": query}

        # Step 2: Build SQL
        sql, params = _build_sql(filters, max_results)

        # Step 3: Execute
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(sql), params).fetchall()

        results = [_jsonable_row(dict(r._mapping)) for r in rows]

        return {
            "ok": True,
            "type": "nl_screener",
            "query": query,
            "filters_applied": filters,
            "results": results[:max_results],
            "total_matches": len(results),
        }

    except Exception as e:
        log.exception("NL screener failed: %s", e)
        return {"ok": False, "error": str(e), "query": query}


def _parse_nl_to_filters(query: str) -> list[dict[str, Any]]:
    """Parse natural language into structured filter list using rule-based patterns."""
    lower = query.lower()
    filters: list[dict[str, Any]] = []

    # Sector detection
    sector_map = {
        "tech": "Technology", "technology": "Technology",
        "healthcare": "Healthcare", "health": "Healthcare", "pharma": "Healthcare",
        "financial": "Financial Services", "financials": "Financial Services", "bank": "Financial Services",
        "energy": "Energy", "oil": "Energy",
        "consumer": "Consumer Cyclical", "retail": "Consumer Cyclical",
        "industrial": "Industrials", "manufacturing": "Industrials",
        "utility": "Utilities", "utilities": "Utilities",
        "real estate": "Real Estate", "reit": "Real Estate",
        "materials": "Basic Materials",
        "communication": "Communication Services", "media": "Communication Services",
        "defensive": "Consumer Defensive", "staples": "Consumer Defensive",
    }
    for keyword, sector in sector_map.items():
        if keyword in lower:
            filters.append({"field": "sector", "operator": "=", "value": sector})
            break

    # PE filters
    import re
    pe_match = re.search(r"p/?e\s*(?:under|below|<|less than)\s*(\d+)", lower)
    if pe_match:
        filters.append({"field": "pe_fwd", "operator": "<", "value": float(pe_match.group(1))})
    pe_match2 = re.search(r"p/?e\s*(?:over|above|>|greater than)\s*(\d+)", lower)
    if pe_match2:
        filters.append({"field": "pe_fwd", "operator": ">", "value": float(pe_match2.group(1))})

    # Explicit market-cap threshold, e.g. "market cap > $5B", "mcap over $500M",
    # "above $10 billion". Units: b/bn/billion → 1e9, m/mm/million → 1e6,
    # t/trillion → 1e12. Checked before the qualitative large/mid/small buckets.
    _MCAP_UNITS = {"t": 1e12, "tn": 1e12, "trillion": 1e12,
                   "b": 1e9, "bn": 1e9, "billion": 1e9,
                   "m": 1e6, "mm": 1e6, "million": 1e6}
    mcap_m = re.search(
        r"(?:market\s*cap|mkt\s*cap|mcap|cap)\s*(?:of\s*)?(over|above|>|greater than|under|below|<|less than|at least|min(?:imum)?)?\s*\$?\s*(\d+(?:\.\d+)?)\s*(t|tn|trillion|bn?|billion|mm?|million)\b",
        lower,
    )
    if mcap_m:
        word, num, unit = mcap_m.group(1), float(mcap_m.group(2)), mcap_m.group(3)
        val = num * _MCAP_UNITS.get(unit, 1.0)
        op = "<" if word in ("under", "below", "<", "less than") else ">"
        filters.append({"field": "market_cap", "operator": op, "value": val})
    # Market cap qualitative buckets (only if no explicit threshold matched)
    elif "large cap" in lower or "large-cap" in lower:
        filters.append({"field": "market_cap", "operator": ">", "value": 10_000_000_000})
    elif "mid cap" in lower or "mid-cap" in lower:
        filters.append({"field": "market_cap", "operator": ">", "value": 2_000_000_000})
        filters.append({"field": "market_cap", "operator": "<", "value": 10_000_000_000})
    elif "small cap" in lower or "small-cap" in lower:
        filters.append({"field": "market_cap", "operator": "<", "value": 2_000_000_000})

    # Literal GARP metrics (2026-05-23). peg + eps_growth are now real
    # columns on factor rows; ROIC has no invested-capital source in the
    # SEC/XBRL factor pipeline yet, so "ROIC >= X" maps to the quality
    # factor proxy. An explicit literal suppresses the GARP factor-proxy
    # tilt below (the literal is more precise).
    _OP = r"(>=|<=|=>|=<|under|below|less than|<|over|above|greater than|at least|>)?"
    has_literal_garp = False
    peg_m = re.search(r"peg\s*(?:ratio)?\s*" + _OP + r"\s*(\d+(?:\.\d+)?)", lower)
    if peg_m:
        word = (peg_m.group(1) or "").strip()
        op = "<" if word in ("", "under", "below", "less than", "<", "<=", "=<") else ">"
        filters.append({"field": "peg", "operator": op, "value": float(peg_m.group(2))})
        has_literal_garp = True
    # Growth literals (EPS / earnings / revenue / sales growth ≥ X%) filter
    # the eps_growth column = forward EPS growth from consensus (revenue-CAGR
    # fallback where consensus is thin).
    eps_g_m = re.search(r"(?:eps|earnings|revenue|sales)\s*growth\s*(?:of\s*)?" + _OP + r"\s*(\d+(?:\.\d+)?)\s*%?", lower)
    if eps_g_m:
        word = (eps_g_m.group(1) or "").strip()
        op = "<" if word in ("under", "below", "less than", "<", "<=", "=<") else ">"
        filters.append({"field": "eps_growth", "operator": op, "value": float(eps_g_m.group(2)) / 100.0})
        has_literal_garp = True
    roic_m = re.search(r"roic\s*(?:of\s*)?" + _OP + r"\s*(\d+(?:\.\d+)?)\s*%?", lower)
    if roic_m:
        # No ROIC column data yet → proxy via the quality factor.
        filters.append({"field": "score_quality", "operator": ">", "value": 0.5})
        has_literal_garp = True

    # GARP / "growth at a reasonable price" INTENT → growth + value factor
    # tilt, but only when no explicit literal metric was supplied above.
    if not has_literal_garp and (
        "garp" in lower or "growth at a reasonable price" in lower or "peg" in lower
    ):
        filters.append({"field": "score_growth", "operator": ">", "value": 0.55})
        filters.append({"field": "score_value", "operator": ">", "value": 0.35})
    elif not has_literal_garp and ("eps growth" in lower or "earnings growth" in lower):
        filters.append({"field": "score_growth", "operator": ">", "value": 0.55})

    # Growth / value / quality / momentum
    if "high growth" in lower or "high-growth" in lower or "fast growing" in lower:
        filters.append({"field": "score_growth", "operator": ">", "value": 0.7})
    if "value" in lower and "stock" in lower:
        filters.append({"field": "score_value", "operator": ">", "value": 0.7})
    if "quality" in lower or "high quality" in lower:
        filters.append({"field": "score_quality", "operator": ">", "value": 0.7})
    if "momentum" in lower:
        filters.append({"field": "score_momentum", "operator": ">", "value": 0.7})

    # Dividend
    if "dividend" in lower or "income" in lower or "yield" in lower:
        div_match = re.search(r"(?:yield|dividend)\s*(?:over|above|>)\s*(\d+(?:\.\d+)?)\s*%?", lower)
        if div_match:
            val = float(div_match.group(1))
            if val > 1: val /= 100  # normalize "3%" to 0.03
            filters.append({"field": "div_yield", "operator": ">", "value": val})
        else:
            filters.append({"field": "div_yield", "operator": ">", "value": 0.02})

    # Low volatility
    if "low vol" in lower or "low volatility" in lower or "defensive" in lower:
        filters.append({"field": "vol_1y", "operator": "<", "value": 0.25})

    # Price filters
    price_match = re.search(r"price\s*(?:under|below|<)\s*\$?(\d+)", lower)
    if price_match:
        filters.append({"field": "price", "operator": "<", "value": float(price_match.group(1))})

    # Default: if no filters parsed, use broad quality+growth screen
    if not filters:
        filters.append({"field": "score_quality", "operator": ">", "value": 0.5})
        filters.append({"field": "market_cap", "operator": ">", "value": 1_000_000_000})

    return filters


def _build_sql(filters: list[dict[str, Any]], limit: int) -> tuple[str, dict]:
    """Build SQL query from structured filters."""
    # Anchor to the latest run that actually carries factor scores. A separate
    # writer periodically injects a handful of score-less rows (market_cap only)
    # into screen_results with a FRESH run_ts; keying on a bare MAX(run_ts)
    # grabs that 7-row stub and every factor filter (score_quality, etc.) then
    # matches nothing → empty screens in chat. Requiring score_quality IS NOT
    # NULL in the run selector skips the stub and picks the real ~499-row run.
    conditions = [
        "run_ts = (SELECT MAX(run_ts) FROM screen_results WHERE score_quality IS NOT NULL)"
    ]
    params: dict[str, Any] = {"lim": limit}

    for i, f in enumerate(filters):
        field = f["field"]
        op = f["operator"]
        val = f["value"]
        param_name = f"p{i}"

        if field not in AVAILABLE_FIELDS:
            continue

        if op == "=" and AVAILABLE_FIELDS[field]["type"] == "text":
            conditions.append(f"{field} = :{param_name}")
            params[param_name] = val
        elif op in ("<", ">", "<=", ">="):
            conditions.append(f"{field} {op} :{param_name}")
            params[param_name] = val

    where = " AND ".join(conditions)

    sql = f"""
        SELECT symbol, sector, industry, market_cap, pe_fwd, ps_fwd, ev_ebitda,
               price, div_yield, score_growth, score_value, score_quality, score_momentum,
               vol_1y, peg, eps_growth, roe
        FROM screen_results
        WHERE {where}
          AND symbol IS NOT NULL
        ORDER BY (COALESCE(score_growth, 0) + COALESCE(score_value, 0) + COALESCE(score_quality, 0) + COALESCE(score_momentum, 0)) DESC
        LIMIT :lim
    """

    return sql, params


# ---------------------------------------------------------------------------
# ETF Screening
# ---------------------------------------------------------------------------


def _run_etf_screen(query: str, max_results: int) -> dict[str, Any]:
    """Screen ETFs using etf_screen_results table."""
    try:
        filters = _parse_etf_filters(query)
        sql, params = _build_etf_sql(filters, max_results)

        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(sql), params).fetchall()

        results = [_jsonable_row(dict(r._mapping)) for r in rows]

        return {
            "ok": True,
            "type": "etf_screener",
            "query": query,
            "filters_applied": filters,
            "results": results[:max_results],
            "total_matches": len(results),
        }
    except Exception as e:
        log.exception("ETF screener failed: %s", e)
        return {"ok": False, "error": str(e), "query": query}


def _parse_etf_filters(query: str) -> list[dict[str, Any]]:
    """Parse NL query into ETF screening filters."""
    import re
    lower = query.lower()
    filters: list[dict[str, Any]] = []

    # Asset class detection
    if "bond" in lower or "fixed income" in lower or "treasury" in lower or "aggregate" in lower:
        filters.append({"field": "asset_class", "operator": "=", "value": "fixed_income"})
    elif "commodity" in lower or "gold" in lower or "alternative" in lower:
        filters.append({"field": "asset_class", "operator": "=", "value": "alternatives"})
    elif "equity" in lower or "stock" in lower:
        filters.append({"field": "asset_class", "operator": "=", "value": "equity"})

    # Expense ratio
    if "low cost" in lower or "low-cost" in lower or "cheap" in lower:
        filters.append({"field": "expense_ratio", "operator": "<", "value": 0.002})
    exp_match = re.search(r"expense\s*(?:ratio)?\s*(?:under|below|<)\s*(\d+(?:\.\d+)?)\s*%?", lower)
    if exp_match:
        val = float(exp_match.group(1))
        if val > 0.5:
            val /= 100  # "0.1%" vs "10" basis points
        filters.append({"field": "expense_ratio", "operator": "<", "value": val})

    # Dividend / yield
    if "dividend" in lower or "income" in lower or "yield" in lower:
        div_match = re.search(r"yield\s*(?:over|above|>)\s*(\d+(?:\.\d+)?)\s*%?", lower)
        if div_match:
            val = float(div_match.group(1))
            if val > 1:
                val /= 100
            filters.append({"field": "dividend_yield", "operator": ">", "value": val})
        elif "high yield" in lower or "high dividend" in lower:
            filters.append({"field": "dividend_yield", "operator": ">", "value": 0.03})
        else:
            filters.append({"field": "dividend_yield", "operator": ">", "value": 0.01})

    # Score / rating
    if "best" in lower or "top" in lower or "strong" in lower:
        filters.append({"field": "etf_score", "operator": ">", "value": 70})
    elif "good" in lower:
        filters.append({"field": "etf_score", "operator": ">", "value": 55})

    # Diversified
    if "diversif" in lower or "broad" in lower:
        filters.append({"field": "holdings_count", "operator": ">", "value": 100})

    # Large AUM / liquid
    if "large" in lower or "liquid" in lower or "popular" in lower:
        filters.append({"field": "aum", "operator": ">", "value": 10_000_000_000})

    # Sector focus
    sector_map = {
        "tech": "Technology", "technology": "Technology",
        "healthcare": "Healthcare", "health": "Healthcare",
        "financial": "Financial Services", "financials": "Financial Services",
        "energy": "Energy", "real estate": "Real Estate",
    }
    for kw, sector in sector_map.items():
        if kw in lower:
            filters.append({"field": "sector", "operator": "=", "value": sector})
            break

    # Default: if no specific filters, sort by score
    if not filters:
        filters.append({"field": "etf_score", "operator": ">", "value": 0})

    return filters


def _build_etf_sql(filters: list[dict[str, Any]], limit: int) -> tuple[str, dict]:
    """Build SQL for ETF screening."""
    conditions = ["run_ts = (SELECT MAX(run_ts) FROM etf_screen_results)"]
    params: dict[str, Any] = {"lim": limit}

    for i, f in enumerate(filters):
        field = f["field"]
        op = f["operator"]
        val = f["value"]
        param_name = f"p{i}"

        if field not in ETF_AVAILABLE_FIELDS:
            continue

        if op == "=" and ETF_AVAILABLE_FIELDS[field]["type"] == "text":
            conditions.append(f"{field} = :{param_name}")
            params[param_name] = val
        elif op in ("<", ">", "<=", ">="):
            conditions.append(f"{field} {op} :{param_name}")
            params[param_name] = val

    where = " AND ".join(conditions)

    sql = f"""
        SELECT symbol, name, asset_class, category, expense_ratio, dividend_yield,
               aum, risk_level, return_1y, volatility_1y, sharpe_ratio,
               holdings_count, top10_weight, etf_score, etf_rating,
               avg_quality_score, sector, region
        FROM etf_screen_results
        WHERE {where}
          AND symbol IS NOT NULL
        ORDER BY COALESCE(etf_score, 0) DESC
        LIMIT :lim
    """

    return sql, params


def refresh_etf_screen(region: str = "us") -> dict[str, Any]:
    """Populate etf_screen_results from etf_reference + etf_analysis.

    Pulls latest ETF analysis data and writes summary rows for screener queries.
    Returns {"ok": True, "count": N}.
    """
    try:
        eng = get_engine()
        now = None
        count = 0

        with eng.connect() as conn:
            # Get all known ETFs with analysis data
            rows = conn.execute(text("""
                SELECT ea.symbol, er.name, ea.asset_class, ea.category,
                       ea.expense_ratio, ea.dividend_yield, ea.aum,
                       ea.return_1y, ea.volatility_1y, ea.sharpe_ratio,
                       ea.holdings_count, ea.top10_weight,
                       ea.etf_score, ea.etf_rating, ea.avg_quality_score,
                       ea.region
                FROM etf_analysis ea
                JOIN etf_reference er ON UPPER(er.symbol) = ea.symbol
                WHERE ea.run_ts = (
                    SELECT MAX(ea2.run_ts) FROM etf_analysis ea2
                    WHERE ea2.symbol = ea.symbol AND ea2.region = ea.region
                )
                  AND ea.region = :region
            """), {"region": region}).fetchall()

            if not rows:
                return {"ok": True, "count": 0, "message": "No ETF analysis data to screen"}

            from datetime import datetime, timezone
            now = datetime.now(timezone.utc).isoformat()

            for r in rows:
                rd = dict(r._mapping)
                # Determine primary sector from category or asset class
                sector = rd.get("category") or rd.get("asset_class") or ""
                risk_level = _etf_risk_level(rd.get("volatility_1y"), rd.get("asset_class"))

                conn.execute(text("""
                    INSERT INTO etf_screen_results (
                        run_ts, symbol, name, asset_class, category,
                        expense_ratio, dividend_yield, aum, risk_level,
                        return_1y, volatility_1y, sharpe_ratio,
                        holdings_count, top10_weight,
                        etf_score, etf_rating, avg_quality_score,
                        sector, region
                    ) VALUES (
                        :run_ts, :symbol, :name, :asset_class, :category,
                        :expense_ratio, :dividend_yield, :aum, :risk_level,
                        :return_1y, :volatility_1y, :sharpe_ratio,
                        :holdings_count, :top10_weight,
                        :etf_score, :etf_rating, :avg_quality_score,
                        :sector, :region
                    )
                """), {
                    "run_ts": now,
                    "symbol": rd["symbol"],
                    "name": rd.get("name"),
                    "asset_class": rd.get("asset_class"),
                    "category": rd.get("category"),
                    "expense_ratio": rd.get("expense_ratio"),
                    "dividend_yield": rd.get("dividend_yield"),
                    "aum": rd.get("aum"),
                    "risk_level": risk_level,
                    "return_1y": rd.get("return_1y"),
                    "volatility_1y": rd.get("volatility_1y"),
                    "sharpe_ratio": rd.get("sharpe_ratio"),
                    "holdings_count": rd.get("holdings_count"),
                    "top10_weight": rd.get("top10_weight"),
                    "etf_score": rd.get("etf_score"),
                    "etf_rating": rd.get("etf_rating"),
                    "avg_quality_score": rd.get("avg_quality_score"),
                    "sector": sector,
                    "region": region,
                })
                count += 1

            conn.commit()

        return {"ok": True, "count": count}

    except Exception as e:
        log.exception("refresh_etf_screen failed: %s", e)
        return {"ok": False, "error": str(e)}


def _etf_risk_level(volatility: float | None, asset_class: str | None) -> str:
    """Classify ETF risk level from volatility."""
    if volatility is None:
        return "unknown"
    if asset_class and asset_class in ("fixed_income", "cash"):
        if volatility < 0.05:
            return "low"
        elif volatility < 0.10:
            return "moderate"
        return "high"
    # Equity / alternatives
    if volatility < 0.12:
        return "low"
    elif volatility < 0.20:
        return "moderate"
    elif volatility < 0.30:
        return "high"
    return "very_high"
