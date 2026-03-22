# app/integrations/fmp.py
"""Financial Modeling Prep (FMP) — stable API integration.

Provides forward estimates, price targets, analyst ratings, and
financial statements via the /stable/ endpoints (post-Aug 2025 migration).

Free tier: 250 calls/day, US coverage, EOD data.
Starter ($29/mo): 300 calls/min, 5yr history, real-time.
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


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    """Make a GET request to FMP stable API. Returns parsed JSON or None."""
    key = _api_key()
    if not key:
        return None
    _throttle()
    url = f"{_BASE_URL}/{path.lstrip('/')}"
    p = dict(params or {})
    p["apikey"] = key
    try:
        resp = requests.get(url, params=p, timeout=_TIMEOUT)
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


# ── Analyst Ratings / Recommendations ────────────────────────────────────────


def get_analyst_recommendations(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch analyst buy/sell/hold recommendations over time."""
    data = _get("analyst-stock-recommendations", {"symbol": symbol})
    if not data or not isinstance(data, list):
        return None
    return data


def get_upgrades_downgrades(symbol: str, limit: int = 20) -> list[dict[str, Any]] | None:
    """Fetch recent analyst upgrades/downgrades with firm names."""
    data = _get("upgrades-downgrades", {"symbol": symbol, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


def get_upgrades_downgrades_consensus(symbol: str) -> dict[str, Any] | None:
    """Fetch consensus upgrade/downgrade summary."""
    data = _get("upgrades-downgrades-consensus", {"symbol": symbol})
    if not data:
        return None
    if isinstance(data, list) and data:
        return data[0]
    if isinstance(data, dict):
        return data
    return None


# ── Key Metrics ──────────────────────────────────────────────────────────────


def get_key_metrics(symbol: str, period: str = "annual", limit: int = 5) -> list[dict[str, Any]] | None:
    """Fetch key financial metrics (PE, PB, ROE, dividend yield, etc.)."""
    data = _get("key-metrics", {"symbol": symbol, "period": period, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


def get_ratios(symbol: str, period: str = "annual", limit: int = 5) -> list[dict[str, Any]] | None:
    """Fetch financial ratios (current ratio, quick ratio, debt/equity, etc.)."""
    data = _get("ratios", {"symbol": symbol, "period": period, "limit": limit})
    if not data or not isinstance(data, list):
        return None
    return data


# ── Institutional Holders ────────────────────────────────────────────────────


def get_institutional_holders(symbol: str) -> list[dict[str, Any]] | None:
    """Fetch top institutional holders for a symbol (may require paid plan)."""
    data = _get("institutional-holder", {"symbol": symbol})
    if not data or not isinstance(data, list):
        return None
    return data
