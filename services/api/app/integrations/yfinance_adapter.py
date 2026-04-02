# app/integrations/yfinance_adapter.py
"""Yahoo Finance adapter — fills ETF data gaps that paid sources don't cover.

yfinance is used ONLY for two fields no paid source provides:
1. Sector weights — 11-sector breakdown
2. Top holdings — refreshed top-10 with current weights

All other ETF data comes from paid, reliable sources:
- AUM: FMP company profile (marketCap)
- Dividend yield: FMP company profile (lastDividend/price)
- Expense ratio: etf_reference seed (stable, rarely changes)
- Price/performance: Polygon/Finnhub
"""
from __future__ import annotations

import logging

import yfinance as yf

log = logging.getLogger(__name__)

# Normalize yfinance sector keys to title-case display names
_SECTOR_NAME_MAP: dict[str, str] = {
    "realestate": "Real Estate",
    "real_estate": "Real Estate",
    "consumer_cyclical": "Consumer Cyclical",
    "consumer_defensive": "Consumer Defensive",
    "communication_services": "Communication Services",
    "financial_services": "Financial Services",
    "basic_materials": "Basic Materials",
    "technology": "Technology",
    "healthcare": "Healthcare",
    "industrials": "Industrials",
    "energy": "Energy",
    "utilities": "Utilities",
}


def get_ticker(symbol: str):
    """Return a yfinance Ticker object."""
    return yf.Ticker(symbol)


def get_etf_sector_weights(symbol: str) -> list[dict] | None:
    """Fetch sector allocation from Yahoo Finance.

    Returns [{"sector": "Technology", "weight_pct": 33.14}, ...] or None.
    yfinance returns keys like 'consumer_cyclical' with decimal weights (0.3314).
    """
    try:
        ticker = yf.Ticker(symbol)
        raw = ticker.funds_data.sector_weightings
        if not raw:
            return None

        result = []
        for sector_key, weight in raw.items():
            # Normalize sector name
            key_lower = str(sector_key).lower().strip()
            display = _SECTOR_NAME_MAP.get(key_lower)
            if not display:
                # Fallback: title-case with underscores replaced
                display = key_lower.replace("_", " ").title()

            # Convert decimal to percentage (0.3314 → 33.14)
            try:
                pct = round(float(weight) * 100, 2)
            except (TypeError, ValueError):
                continue

            if pct > 0:
                result.append({"sector": display, "weight_pct": pct})

        if not result:
            return None

        return sorted(result, key=lambda x: -x["weight_pct"])

    except Exception as e:
        log.warning("get_etf_sector_weights(%s) failed: %s", symbol, e)
        return None


def get_etf_top_holdings(symbol: str) -> list[dict] | None:
    """Fetch top holdings from Yahoo Finance.

    Returns [{"symbol": "NVDA", "name": "NVIDIA Corp", "weight_pct": 7.31}, ...] or None.
    yfinance returns weight as decimal (0.073) → convert to pct (7.3).
    """
    try:
        ticker = yf.Ticker(symbol)
        df = ticker.funds_data.top_holdings
        if df is None or df.empty:
            return None

        result = []
        for sym, row in df.iterrows():
            holding: dict = {"symbol": str(sym).upper()}

            # Name from the 'Name' column if present
            if "Name" in row.index:
                holding["name"] = str(row["Name"])

            # Weight: 'Holding Percent' column, decimal → pct
            if "Holding Percent" in row.index:
                try:
                    pct = round(float(row["Holding Percent"]) * 100, 2)
                    holding["weight_pct"] = pct
                except (TypeError, ValueError):
                    holding["weight_pct"] = 0.0
            else:
                holding["weight_pct"] = 0.0

            if holding["weight_pct"] > 0:
                result.append(holding)

        if not result:
            return None

        return sorted(result, key=lambda x: -x["weight_pct"])

    except Exception as e:
        log.warning("get_etf_top_holdings(%s) failed: %s", symbol, e)
        return None


def get_etf_fund_info(symbol: str) -> dict | None:
    """Fetch total holdings count and fund category from Yahoo Finance.

    Returns {"total_holdings": 503, "category": "Large Blend"} or None.
    Used to provide accurate full-ETF holdings count (vs top-10 only).
    """
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info
        if not info:
            return None

        result: dict = {}

        # Total number of holdings in the ETF
        th = info.get("totalHoldings")
        if th is not None:
            try:
                result["total_holdings"] = int(th)
            except (TypeError, ValueError):
                pass

        # Fund category (e.g., "Large Blend", "Foreign Large Blend")
        cat = info.get("category")
        if cat:
            result["category"] = str(cat)

        # Legal type (e.g., "Exchange Traded Fund")
        lt = info.get("legalType")
        if lt:
            result["legal_type"] = str(lt)

        return result if result else None

    except Exception as e:
        log.warning("get_etf_fund_info(%s) failed: %s", symbol, e)
        return None
