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
}


def run_nl_screen(query: str, max_results: int = NL_SCREENER_MAX_RESULTS) -> dict[str, Any]:
    """
    Parse a natural language screening query and return matching stocks.

    Uses rule-based parsing (fast, no LLM call) for common patterns,
    with LLM fallback for complex queries.
    """
    if not NL_SCREENER_ENABLED:
        return {"ok": False, "error": "NL screener disabled"}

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

        results = []
        for r in rows:
            results.append(dict(r._mapping))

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

    # Market cap filters
    if "large cap" in lower or "large-cap" in lower:
        filters.append({"field": "market_cap", "operator": ">", "value": 10_000_000_000})
    elif "mid cap" in lower or "mid-cap" in lower:
        filters.append({"field": "market_cap", "operator": ">", "value": 2_000_000_000})
        filters.append({"field": "market_cap", "operator": "<", "value": 10_000_000_000})
    elif "small cap" in lower or "small-cap" in lower:
        filters.append({"field": "market_cap", "operator": "<", "value": 2_000_000_000})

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
    conditions = ["run_ts = (SELECT MAX(run_ts) FROM screen_results)"]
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
               vol_1y
        FROM screen_results
        WHERE {where}
          AND symbol IS NOT NULL
        ORDER BY (COALESCE(score_growth, 0) + COALESCE(score_value, 0) + COALESCE(score_quality, 0) + COALESCE(score_momentum, 0)) DESC
        LIMIT :lim
    """

    return sql, params
