from __future__ import annotations

import os
import time
import logging
from datetime import datetime, timezone
from typing import Any

import requests

from ..core.config import settings

# Polygon (formerly Massive) base API endpoint.
_BASE_URL = "https://api.polygon.io"
logger = logging.getLogger(__name__)

_CALLS_WINDOW: list[float] = []
_POLYGON_MAX_CALLS_PER_MIN = int((os.getenv("POLYGON_MAX_CALLS_PER_MIN", "30") or "30"))
_POLYGON_MIN_INTERVAL_SECONDS = float((os.getenv("POLYGON_MIN_INTERVAL_SECONDS", "0.25") or "0.25"))
_POLYGON_MAX_WAIT_SECONDS = float((os.getenv("POLYGON_MAX_WAIT_SECONDS", "65") or "65"))
_POLYGON_MAX_RETRIES = int((os.getenv("POLYGON_MAX_RETRIES", "2") or "2"))


def _seconds_until_allowed() -> float:
    now = time.time()
    cutoff = now - 60.0
    while _CALLS_WINDOW and _CALLS_WINDOW[0] < cutoff:
        _CALLS_WINDOW.pop(0)

    wait_seconds = 0.0
    if len(_CALLS_WINDOW) >= _POLYGON_MAX_CALLS_PER_MIN:
        wait_seconds = max(wait_seconds, max(0.0, 60.0 - (now - _CALLS_WINDOW[0])))
    if _CALLS_WINDOW and (now - _CALLS_WINDOW[-1]) < _POLYGON_MIN_INTERVAL_SECONDS:
        wait_seconds = max(wait_seconds, _POLYGON_MIN_INTERVAL_SECONDS - (now - _CALLS_WINDOW[-1]))
    return max(0.0, wait_seconds)


def _record_call() -> None:
    _CALLS_WINDOW.append(time.time())


def _fetch_json(path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    api_key = (settings.POLYGON_API_KEY or "").strip()
    if not api_key:
        return None
    started = time.time()
    while True:
        wait_s = _seconds_until_allowed()
        if wait_s <= 0:
            break
        if (time.time() - started + wait_s) > _POLYGON_MAX_WAIT_SECONDS:
            logger.warning("polygon rate-limit wait exceeded max wait for path=%s", path)
            return None
        time.sleep(min(wait_s, 1.0))

    q = dict(params or {})
    q["apiKey"] = api_key
    for attempt in range(max(1, _POLYGON_MAX_RETRIES + 1)):
        _record_call()
        try:
            r = requests.get(f"{_BASE_URL}{path}", params=q, timeout=10)
        except Exception:
            return None
        if r.status_code == 429:
            retry_after = 0.0
            try:
                retry_after = float(r.headers.get("Retry-After") or 0.0)
            except Exception:
                retry_after = 0.0
            sleep_s = max(1.0, retry_after) if retry_after > 0 else float(min(60, 2 ** attempt))
            if attempt >= _POLYGON_MAX_RETRIES:
                logger.warning("polygon 429 rate-limited path=%s attempt=%s", path, attempt)
                return None
            time.sleep(sleep_s)
            continue
        if r.status_code >= 400:
            return None
        try:
            data = r.json()
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        return data
    return None


def get_last_trade(symbol: str) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    data = _fetch_json(f"/v2/last/trade/{sym}")
    if not data:
        return None
    result = data.get("results")
    if isinstance(result, dict):
        return result
    return None


def get_previous_close(symbol: str) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    data = _fetch_json(f"/v2/aggs/ticker/{sym}/prev", {"adjusted": "true"})
    if not data:
        return None
    rows = data.get("results")
    if isinstance(rows, list) and rows:
        first = rows[0]
        if isinstance(first, dict):
            return first
    return None


def get_daily_aggs(symbol: str, *, from_ts: int, to_ts: int, adjusted: bool = True) -> list[dict[str, Any]]:
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    from_day = datetime.fromtimestamp(int(from_ts), tz=timezone.utc).date().isoformat()
    to_day = datetime.fromtimestamp(int(to_ts), tz=timezone.utc).date().isoformat()
    data = _fetch_json(
        f"/v2/aggs/ticker/{sym}/range/1/day/{from_day}/{to_day}",
        {
            "adjusted": "true" if adjusted else "false",
            "sort": "asc",
            "limit": 50000,
        },
    )
    if not data:
        return []
    rows = data.get("results")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict):
            out.append(row)
    return out


def get_options_snapshot(
    symbol: str,
    *,
    limit: int = 250,
    expiry_within_days: int = 90,
) -> list[dict[str, Any]]:
    """Fetch options chain snapshot for a US equity.

    Returns near-term contracts (expiring within expiry_within_days) sorted by
    descending day volume so unusual activity floats to the top.
    Each element contains: details.contract_type, details.strike_price,
    details.expiration_date, day.volume, day.vwap, open_interest.
    Returns empty list on any error or missing API key.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    if not (settings.POLYGON_API_KEY or "").strip():
        return []
    from datetime import date, timedelta
    today = date.today().isoformat()
    max_expiry = (date.today() + timedelta(days=expiry_within_days)).isoformat()
    data = _fetch_json(
        f"/v3/snapshot/options/{sym}",
        {
            "limit": max(1, int(limit)),
            "expiration_date.gte": today,
            "expiration_date.lte": max_expiry,
            "sort": "day.volume",
            "order": "desc",
        },
    )
    if not data:
        return []
    rows = data.get("results")
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict)]


def get_ticker_news(
    symbol: str,
    *,
    limit: int = 50,
    lookback_days: int = 14,
) -> list[dict[str, Any]]:
    """Fetch recent news articles for a ticker via Polygon News API.

    Returns articles sorted by descending publication date (newest first).
    Each element contains: title, published_utc, insights (list of per-ticker
    sentiment dicts with keys: ticker, sentiment, sentiment_reasoning).
    Returns empty list on missing API key, errors, or no results.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    if not (settings.POLYGON_API_KEY or "").strip():
        return []
    from datetime import date, timedelta
    since = (date.today() - timedelta(days=lookback_days)).isoformat()
    data = _fetch_json(
        "/v2/reference/news",
        {
            "ticker": sym,
            "limit": max(1, int(limit)),
            "sort": "published_utc",
            "order": "desc",
            "published_utc.gte": since,
        },
    )
    if not data:
        return []
    rows = data.get("results")
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict)]


def search_tickers(query: str, *, limit: int = 8) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    lim = max(1, int(limit))
    data = _fetch_json(
        "/v3/reference/tickers",
        {
            "search": q,
            "market": "stocks",
            "active": "true",
            "sort": "ticker",
            "order": "asc",
            "limit": lim,
        },
    )
    if not isinstance(data, dict):
        return []
    rows = data.get("results")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        sym = str(row.get("ticker") or "").upper().strip()
        if not sym:
            continue
        out.append(
            {
                "symbol": sym,
                "description": row.get("name"),
                "type": row.get("type"),
                "exchange": row.get("primary_exchange"),
                "source": "polygon",
            }
        )
        if len(out) >= lim:
            break
    return out
