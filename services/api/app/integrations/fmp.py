# app/integrations/fmp.py
"""Financial Modeling Prep (FMP) — stable API integration.

Provides forward estimates, price targets, analyst ratings, and
financial statements via the /stable/ endpoints (post-Aug 2025 migration).

Basic and Starter personal plans provide US market coverage. International
reference records may resolve, but historical EOD access is separately gated.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import requests

from ..core.config import settings

log = logging.getLogger(__name__)

_BASE_URL = "https://financialmodelingprep.com/stable"
_MIN_INTERVAL = float(os.getenv("FMP_MIN_INTERVAL_SECONDS", "0.5"))
_LAST_CALL_TS: float = 0.0
_TIMEOUT = int(os.getenv("FMP_TIMEOUT_SECONDS", "15"))


def _api_key() -> str:
    return (settings.FMP_API_KEY or "").strip()


def _throttle() -> None:
    global _LAST_CALL_TS
    now = time.monotonic()
    elapsed = now - _LAST_CALL_TS
    if elapsed < _MIN_INTERVAL:
        time.sleep(_MIN_INTERVAL - elapsed)
    _LAST_CALL_TS = time.monotonic()


# The two segmentation endpoints answer 402 "Premium Query Parameter" for
# every symbol on the current (Starter) plan; the daily driver refresh was
# calling both per name for nothing (register items 2 and 19). They are off
# unless the plan is upgraded and the flag set. Other endpoints 402 per
# SYMBOL (a non-US name, or a ticker that does not exist), so a 402 is
# remembered per (path, symbol) for the life of the process and that pair is
# not requested again; the same path still goes out for other symbols.
FMP_PREMIUM_ENDPOINTS_ENABLED = os.getenv("FMP_PREMIUM_ENDPOINTS_ENABLED", "0").lower() in ("1", "true", "yes")
PREMIUM_PATHS = frozenset({"revenue-product-segmentation", "revenue-geographic-segmentation"})
_denied: set[tuple[str, str]] = set()


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    """Make a GET request to FMP stable API. Returns parsed JSON or None."""
    key = _api_key()
    if not key:
        return None
    clean = path.strip("/")
    sym = str((params or {}).get("symbol") or "").upper()
    if clean in PREMIUM_PATHS and not FMP_PREMIUM_ENDPOINTS_ENABLED:
        log.debug("fmp %s skipped: not on the current plan", clean)
        return None
    if (clean, sym) in _denied:
        log.debug("fmp %s skipped for %s: answered 402 earlier this process", clean, sym)
        return None
    _throttle()
    url = f"{_BASE_URL}/{path.lstrip('/')}"
    p = dict(params or {})
    p["apikey"] = key
    try:
        resp = requests.get(url, params=p, timeout=_TIMEOUT)
        if resp.status_code == 402:
            _denied.add((clean, sym))
            log.warning("fmp %s returned 402 for %s; not requesting that pair again this process: %s", path, sym or "-", resp.text[:120])
            return None
        if resp.status_code != 200:
            log.warning("fmp %s returned %d: %s", path, resp.status_code, resp.text[:200])
            return None
        data = resp.json()
        if isinstance(data, dict) and "Error Message" in data:
            log.warning("fmp %s error: %s", path, data["Error Message"][:200])
            return None
        return data
    except Exception as e:
        log.warning("fmp %s failed: %s", path, e)
        return None


# ── Company Profile ──────────────────────────────────────────────────────────


def get_company_profile(symbol: str) -> dict[str, Any] | None:
    """Fetch company profile: beta, 52w range, mktCap, price, sector, industry."""
    data = _get("/profile", {"symbol": symbol})
    if isinstance(data, list) and data:
        return data[0]
    return data if isinstance(data, dict) else None


# ── Forward Estimates ────────────────────────────────────────────────────────


def get_analyst_estimates(
    symbol: str,
    period: str = "annual",
    limit: int = 5,
) -> list[dict[str, Any]] | None:
    """Fetch analyst forward estimates (EPS, revenue, EBITDA, net income).

    Returns list of dicts with keys:
        symbol, date, epsAvg, epsHigh, epsLow,
        revenueAvg, revenueHigh, revenueLow,
        ebitdaAvg, netIncomeAvg, numAnalystsEps, numAnalystsRevenue, ...
    """
    data = _get("analyst-estimates", {"symbol": symbol, "period": period, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


def get_analyst_estimates_quarterly(symbol: str, limit: int = 8) -> list[dict[str, Any]] | None:
    """Fetch quarterly analyst estimates."""
    return get_analyst_estimates(symbol, period="quarter", limit=limit)


def get_revenue_segmentation(
    symbol: str,
    *,
    structure: str = "flat",
    period: str = "annual",
) -> list[dict[str, Any]] | None:
    """Fetch revenue-by-product-segment history via FMP `/stable/revenue-product-segmentation`.

    Phase 6.1a primary source for `company_segments`. UBER smoke test
    confirmed structured data exists for major filers (Delivery / Freight /
    Mobility broken out per FY).

    Returns list of dicts shaped like:
        [{"symbol": "UBER", "fiscalYear": 2025, "period": "FY",
          "reportedCurrency": "USD", "date": "2025-12-31",
          "data": {"Delivery": 17248000000, "Freight": 5099000000, ...}}, ...]

    Use `period="annual"` (default) for FY rows or `period="quarterly"` for
    quarterly granularity. None on any failure (no segment data is a
    legitimate provider miss for small/non-US filers).
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    data = _get(
        "revenue-product-segmentation",
        {"symbol": sym, "structure": structure, "period": period},
    )
    if not data or not isinstance(data, list):
        return None
    return data


def get_geographic_segmentation(
    symbol: str,
    *,
    structure: str = "flat",
    period: str = "annual",
) -> list[dict[str, Any]] | None:
    """Counterpart to `get_revenue_segmentation` — geographic breakdown.

    Same shape as product segmentation. Useful for symbols where the
    geo cut tells the story better than the product cut (e.g. APPL,
    most banks, oil & gas). Phase 6.1a writes both to `company_segments`
    when available; downstream code can pick either based on the
    risk/opportunity `segment_affected` field's natural axis.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    data = _get(
        "revenue-geographic-segmentation",
        {"symbol": sym, "structure": structure, "period": period},
    )
    if not data or not isinstance(data, list):
        return None
    return data


def get_earnings_history(symbol: str, limit: int = 32) -> list[dict[str, Any]] | None:
    """Fetch historical earnings actuals + estimates via FMP /stable/earnings.

    Unlike `finnhub.get_earnings_surprises` (free-tier capped at 4 quarters),
    this endpoint returns up to ~32 quarters of history. The Level-4
    assumption-calibration feedback loop needs ≥8 quarters per symbol, which
    means FMP is the authoritative source on the free tier.

    Returns list of dicts with keys:
        symbol, date, epsActual, epsEstimated, revenueActual,
        revenueEstimated, lastUpdated

    Rows where `epsActual is None` are future announcements — callers should
    filter those out before writing to earnings_actuals.
    """
    data = _get("earnings", {"symbol": symbol, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


# ── Price Targets ────────────────────────────────────────────────────────────


def get_price_target_consensus(symbol: str) -> dict[str, Any] | None:
    """Fetch consensus price target (high, low, median, average).

    Returns dict with keys:
        symbol, targetHigh, targetLow, targetConsensus, targetMedian
    """
    data = _get("price-target-consensus", {"symbol": symbol})
    if not data:
        return None
    if isinstance(data, list) and data:
        return data[0]
    if isinstance(data, dict):
        return data
    return None


def get_price_targets(symbol: str, limit: int = 20) -> list[dict[str, Any]] | None:
    """Fetch individual analyst price targets with dates and analyst names."""
    data = _get("price-target", {"symbol": symbol, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


# ── Earnings Calendar ────────────────────────────────────────────────────────


def get_earnings_calendar(from_date: str, to_date: str) -> list[dict[str, Any]] | None:
    """Fetch batch earnings calendar for a date range.

    Returns list of dicts with keys: symbol, date, eps, epsEstimated, revenue,
    revenueEstimated, fiscalDateEnding, updatedFromDate.
    """
    data = _get("earning-calendar", {"from": from_date, "to": to_date})
    if not data or not isinstance(data, list):
        return None
    return data


# ── Analyst Ratings / Recommendations ────────────────────────────────────────


def get_analyst_recommendations(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch analyst buy/sell/hold recommendations over time.
    NOTE: 'analyst-stock-recommendations' returns 404 on FMP stable API (Starter tier).
    Disabled to avoid spamming 404s that slow down the analyst run.
    """
    return None


def get_upgrades_downgrades(symbol: str, limit: int = 20) -> list[dict[str, Any]] | None:
    """Fetch recent analyst upgrades/downgrades with firm names.
    NOTE: 'upgrades-downgrades' returns 404 on FMP stable API (Starter tier).
    Disabled to avoid spamming 404s that slow down the analyst run.
    """
    return None


def get_upgrades_downgrades_consensus(symbol: str) -> dict[str, Any] | None:
    """Fetch consensus upgrade/downgrade summary.
    NOTE: 'upgrades-downgrades-consensus' returns 404 on FMP stable API (Starter tier).
    Disabled to avoid spamming 404s that slow down the analyst run.
    """
    return None


# ── Key Metrics ──────────────────────────────────────────────────────────────


def get_key_metrics(symbol: str, period: str = "annual", limit: int = 5) -> list[dict[str, Any]] | None:
    """Fetch key financial metrics (PE, PB, ROE, dividend yield, etc.)."""
    data = _get("key-metrics", {"symbol": symbol, "period": period, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


def get_market_cap_from_key_metrics(symbol: str) -> float | None:
    """F2 — extract `marketCap` from FMP key-metrics. Used by the screener's
    `resolve_market_cap` chain when the profile endpoint returns null.

    FMP's profile and key-metrics endpoints sometimes disagree on staleness;
    one being null does not mean the other is. Returns None if either the
    call fails or every available row's marketCap is null.
    """
    try:
        rows = get_key_metrics(symbol, period="annual", limit=2) or []
        for row in rows:
            mc = row.get("marketCap") if isinstance(row, dict) else None
            if mc is not None:
                try:
                    mc_f = float(mc)
                    if mc_f > 0:
                        return mc_f
                except (TypeError, ValueError):
                    continue
    except Exception:
        return None
    return None


def get_ratios(symbol: str, period: str = "annual", limit: int = 5) -> list[dict[str, Any]] | None:
    """Fetch financial ratios (current ratio, quick ratio, debt/equity, etc.)."""
    data = _get("ratios", {"symbol": symbol, "period": period, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


# ── Institutional Holders ────────────────────────────────────────────────────


# ── ETF Holdings ────────────────────────────────────────────────────────────


def get_etf_holders(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch full ETF constituent holdings from FMP.

    Returns list of dicts with keys like:
        asset, weight, sharesNumber, marketValue, ...
    Returns None on failure or empty result.
    """
    data = _get("/etf-holder", {"symbol": symbol.upper()})
    if isinstance(data, list) and data:
        return data
    return None


def get_etf_sector_weighting(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch ETF sector allocation from FMP.

    Returns list of dicts like:
        [{"sector": "Technology", "weightPercentage": "25.50%"}, ...]
    Returns None on failure or empty result.
    """
    data = _get("/sector-weighting", {"symbol": symbol.upper()})
    if isinstance(data, list) and data:
        return data
    return None


def get_etf_country_weighting(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch ETF geographic allocation from FMP.

    Returns list of dicts like:
        [{"country": "United States", "weightPercentage": "65.30%"}, ...]
    Returns None on failure or empty result.
    """
    data = _get("/country-weighting", {"symbol": symbol.upper()})
    if isinstance(data, list) and data:
        return data
    return None


def get_etf_info(symbol: str) -> dict[str, Any] | None:
    """Fetch ETF metadata from FMP (expense ratio, AUM, nav price, etc.).

    Returns dict or None on failure.
    """
    data = _get("/information", {"symbol": symbol.upper()})
    if isinstance(data, list) and data:
        return data[0]
    if isinstance(data, dict) and data:
        return data
    return None


# ── Institutional Holders ────────────────────────────────────────────────────


def get_institutional_holders(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch top institutional holders for a symbol (may require paid plan)."""
    data = _get("institutional-holder", {"symbol": symbol})
    if not data or not isinstance(data, list):
        return None
    return data


# ── Quote ────────────────────────────────────────────────────────────────────


def get_quote(symbol: str) -> dict[str, Any] | None:
    """Fetch a quote when the configured FMP entitlement supports the symbol.

    International reference records do not imply quote or history entitlement.
    Returns dict with keys: price, changesPercentage, change, dayLow, dayHigh,
    volume, avgVolume, marketCap, name, exchange, currency, etc.
    """
    data = _get("/quote", {"symbol": symbol.upper()})
    if isinstance(data, list) and data:
        return data[0]
    if isinstance(data, dict) and data:
        return data
    return None


# ── Historical Daily Prices ─────────────────────────────────────────────────


def get_historical_daily(symbol: str, limit: int = 500) -> list[dict[str, Any]] | None:
    """Fetch historical daily OHLCV from FMP.

    Returns list of dicts with keys: date, open, high, low, close, volume,
    adjClose, changePercent, etc.  Sorted most-recent-first by FMP.
    Starter covers eligible US symbols only. Returns None on failure.
    """
    data = _get(
        "historical-price-eod/full",
        {"symbol": symbol.upper(), "from": "2024-01-01"},
    )
    if isinstance(data, list) and data:
        return data
    if isinstance(data, dict):
        rows = data.get("historical")
        if isinstance(rows, list):
            return rows
    return None


# ── Forex Rates ─────────────────────────────────────────────────────────────


def get_forex_rate(from_currency: str, to_currency: str = "USD") -> float | None:
    """Fetch current FX rate. Returns price of 1 unit of from_currency in to_currency."""
    pair = f"{from_currency.upper()}{to_currency.upper()}"
    data = _get("/forex", {"symbol": pair})
    if isinstance(data, list) and data:
        price = data[0].get("price") or data[0].get("bid")
        if price:
            return float(price)
    if isinstance(data, dict):
        price = data.get("price") or data.get("bid")
        if price:
            return float(price)
    return None


# ── Stock Splits ────────────────────────────────────────────────────────────


def get_stock_splits(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch the full split history for a symbol via FMP `/stable/splits`.

    Phase 7.33 foundation. Returns list of dicts with keys:
        symbol   — ticker
        date     — ex-date (ISO YYYY-MM-DD)
        numerator, denominator — ratio components (10 / 1 for NVDA's 10:1)
        splitType — always "stock-split" for this endpoint

    Starter-tier compatible (part of the free /stable/ surface). On
    free-tier rate exhaustion or unknown symbol, returns None;
    splits_engine treats None as "nothing known" (no-op) rather than
    "no splits" (an affirmative fact we'd only trust from a fresh call).

    Endpoint path note: FMP uses `/stable/splits` (not
    `/stable/stock-splits`, which 404s). The legacy
    `/api/v3/historical-price-full/stock_split/SYMBOL` endpoint was
    retired after Aug 31 2025.

    A symbol with no splits in history returns an empty list; callers
    should distinguish between `None` (call failed / unknown) and
    `[]` (vendor confirms no splits on record).
    """
    data = _get("/splits", {"symbol": symbol})
    if data is None:
        return None
    if isinstance(data, list):
        return data
    # Unexpected shape — treat as failure rather than assert.
    return None


# ── IPO Calendar ────────────────────────────────────────────────────────────


def get_ipo_calendar(from_date: str, to_date: str) -> list[dict[str, Any]] | None:
    """Fetch IPO calendar for a date range. Returns list of IPO entries or None."""
    data = _get("/ipos-calendar", {"from": from_date, "to": to_date})
    if data is None:
        return None
    if isinstance(data, list):
        return data
    return None
