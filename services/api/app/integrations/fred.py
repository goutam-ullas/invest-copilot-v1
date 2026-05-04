# app/integrations/fred.py
"""Lightweight client for Federal Reserve Economic Data (FRED).

Used by the equity_risk_premium engine for 10y UST yield (DGS10) and
10y breakeven inflation (T10YIE). Free API; one-line signup at
https://fred.stlouisfed.org/docs/api/api_key.html.

Returns the most-recent observation for a series. Falls back to None
when the API key isn't configured or the request fails — callers
decide on the fallback path.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Optional

import requests

from ..core.config import settings

log = logging.getLogger(__name__)

_BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
_TIMEOUT_SECS = 8

# In-process cache keyed by series_id. Each entry: (expires_at, value).
# Refreshing every 1h is plenty for daily series.
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_TTL_SECS = 3600


def _cache_get(series_id: str) -> Optional[dict]:
    entry = _CACHE.get(series_id)
    if not entry:
        return None
    expires_at, value = entry
    if time.time() > expires_at:
        return None
    return value


def _cache_put(series_id: str, value: dict) -> None:
    _CACHE[series_id] = (time.time() + _CACHE_TTL_SECS, value)


def latest_observation(series_id: str) -> Optional[dict]:
    """Return the most-recent non-NA observation for a FRED series.

    Shape: {"series_id": str, "value": float, "date": str (ISO), "as_of": str}
    Returns None on missing key, missing data, or HTTP failure.
    """
    cached = _cache_get(series_id)
    if cached is not None:
        return cached

    api_key = settings.FRED_API_KEY
    if not api_key:
        log.warning("FRED_API_KEY not set — cannot fetch %s", series_id)
        return None

    params = {
        "series_id": series_id,
        "api_key": api_key,
        "file_type": "json",
        "sort_order": "desc",
        "limit": 10,  # in case the most recent is "."
    }
    try:
        resp = requests.get(_BASE_URL, params=params, timeout=_TIMEOUT_SECS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as e:
        log.warning("FRED %s fetch failed: %s", series_id, e)
        return None

    obs = payload.get("observations") or []
    for o in obs:
        v = o.get("value")
        if v is None or v == "" or v == ".":
            continue
        try:
            value_float = float(v)
        except Exception:
            continue
        result = {
            "series_id": series_id,
            "value": value_float,
            "date": o.get("date"),
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
        _cache_put(series_id, result)
        return result

    log.warning("FRED %s returned no usable observations", series_id)
    return None


def ten_year_treasury_yield() -> Optional[float]:
    """Most-recent 10y UST yield as a decimal (e.g. 0.0420)."""
    obs = latest_observation("DGS10")
    if not obs:
        return None
    return obs["value"] / 100.0


def ten_year_breakeven_inflation() -> Optional[float]:
    """Most-recent 10y breakeven inflation rate as a decimal (e.g. 0.0240)."""
    obs = latest_observation("T10YIE")
    if not obs:
        return None
    return obs["value"] / 100.0
