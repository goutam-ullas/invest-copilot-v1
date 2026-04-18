# app/integrations/finnhub.py
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

import requests
from requests import RequestException

from ..core.config import settings

_BASE_URL = "https://finnhub.io/api/v1"

_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_CALLS_WINDOW: list[float] = []

_TTL_SECONDS = int((__import__("os").getenv("FINNHUB_TTL_SECONDS", "900") or "900"))
_MAX_CALLS_PER_MIN = int((__import__("os").getenv("FINNHUB_MAX_CALLS_PER_MIN", "30") or "30"))
_MIN_INTERVAL_SECONDS = float((__import__("os").getenv("FINNHUB_MIN_INTERVAL_SECONDS", "0.5") or "0.5"))
_MAX_WAIT_SECONDS = float((__import__("os").getenv("FINNHUB_MAX_WAIT_SECONDS", "65") or "65"))


def _seconds_until_allowed() -> float:
    now = time.time()
    cutoff = now - 60.0
    while _CALLS_WINDOW and _CALLS_WINDOW[0] < cutoff:
        _CALLS_WINDOW.pop(0)

    wait_seconds = 0.0
    if len(_CALLS_WINDOW) >= _MAX_CALLS_PER_MIN:
        wait_seconds = max(wait_seconds, max(0.0, 60.0 - (now - _CALLS_WINDOW[0])))
    if _CALLS_WINDOW and (now - _CALLS_WINDOW[-1]) < _MIN_INTERVAL_SECONDS:
        wait_seconds = max(wait_seconds, _MIN_INTERVAL_SECONDS - (now - _CALLS_WINDOW[-1]))
    return max(0.0, wait_seconds)


def _record_call() -> None:
    _CALLS_WINDOW.append(time.time())


def _get_cached(key: tuple[str, str]) -> dict[str, Any] | None:
    item = _CACHE.get(key)
    if not item:
        return None
    if (time.time() - float(item.get("ts") or 0)) > _TTL_SECONDS:
        _CACHE.pop(key, None)
        return None
    return item.get("data")


def _set_cached(key: tuple[str, str], data: dict[str, Any]) -> None:
    _CACHE[key] = {"ts": time.time(), "data": data}


def _fetch_json(path: str, params: dict[str, Any]) -> Any:
    if not settings.FINNHUB_API_KEY:
        return None
    started = time.time()
    while True:
        wait_s = _seconds_until_allowed()
        if wait_s <= 0:
            break
        if (time.time() - started + wait_s) > _MAX_WAIT_SECONDS:
            return None
        time.sleep(min(wait_s, 1.0))

    url = f"{_BASE_URL}{path}"
    params = {**params, "token": settings.FINNHUB_API_KEY}
    _record_call()
    try:
        r = requests.get(url, params=params, timeout=10)
    except RequestException:
        return None
    if r.status_code >= 400:
        return None
    try:
        data = r.json()
    except Exception:
        return None
    return data


def get_quote(symbol: str) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    key = ("quote", sym)
    cached = _get_cached(key)
    if cached:
        return cached
    data = _fetch_json("/quote", {"symbol": sym})
    if not isinstance(data, dict):
        return None
    _set_cached(key, data)
    return data


def get_price_target(symbol: str) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    key = ("price-target", sym)
    cached = _get_cached(key)
    if cached:
        return cached
    data = _fetch_json("/stock/price-target", {"symbol": sym})
    if not isinstance(data, dict):
        return None
    _set_cached(key, data)
    return data


def get_recommendation(symbol: str) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    key = ("recommendation", sym)
    cached = _get_cached(key)
    if cached:
        return cached
    data = _fetch_json("/stock/recommendation", {"symbol": sym})
    if not data:
        return None
    # Finnhub returns a list; pick latest if present.
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        return None
    _set_cached(key, data)
    return data


def get_candles(symbol: str, *, resolution: str, from_ts: int, to_ts: int) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    res = (resolution or "").strip() or "D"
    key = ("candles", f"{sym}:{res}:{from_ts}:{to_ts}")
    cached = _get_cached(key)
    if cached:
        return cached
    data = _fetch_json(
        "/stock/candle",
        {"symbol": sym, "resolution": res, "from": int(from_ts), "to": int(to_ts)},
    )
    if not data or not isinstance(data, dict):
        return None
    if data.get("s") != "ok":
        return None
    _set_cached(key, data)
    return data


def get_earnings_surprises(symbol: str, limit: int = 8) -> list[dict[str, Any]]:
    """GET /stock/earnings — historical EPS actuals vs estimates, newest first."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    key = ("earnings", sym)
    cached = _get_cached(key)
    if isinstance(cached, list):
        return cached[:limit]
    data = _fetch_json("/stock/earnings", {"symbol": sym, "limit": limit})
    if not isinstance(data, list):
        return []
    _set_cached(key, data)
    return data[:limit]


def get_eps_estimates(symbol: str, freq: str = "quarterly") -> list[dict[str, Any]]:
    """GET /stock/eps-estimate — forward consensus EPS estimates, period-sorted."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    key = ("eps_estimate", sym)
    cached = _get_cached(key)
    if isinstance(cached, list):
        return cached
    data = _fetch_json("/stock/eps-estimate", {"symbol": sym, "freq": freq})
    if not isinstance(data, dict):
        return []
    rows = data.get("data") or []
    if not isinstance(rows, list):
        return []
    _set_cached(key, rows)
    return rows


def get_short_interest(symbol: str) -> dict[str, Any] | None:
    """GET /stock/short-interest — short interest data (short %, days to cover, trend)."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    from_date = (datetime.utcnow() - timedelta(days=120)).strftime("%Y-%m-%d")
    to_date = datetime.utcnow().strftime("%Y-%m-%d")
    key = ("short_interest", f"{sym}:{from_date}")
    cached = _get_cached(key)
    if isinstance(cached, dict):
        return cached
    data = _fetch_json("/stock/short-interest", {"symbol": sym, "from": from_date, "to": to_date})
    if not isinstance(data, dict):
        return None
    _set_cached(key, data)
    return data


def get_upgrade_downgrade(symbol: str, lookback_days: int = 90) -> list[dict[str, Any]]:
    """GET /stock/upgrade-downgrade — analyst rating actions (upgrades/downgrades)."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    from_date = (datetime.utcnow() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    key = ("upgrade_downgrade", f"{sym}:{from_date}")
    cached = _get_cached(key)
    if isinstance(cached, list):
        return cached
    data = _fetch_json("/stock/upgrade-downgrade", {"symbol": sym, "from": from_date})
    if not isinstance(data, list):
        return []
    _set_cached(key, data)
    return data


def get_insider_sentiment(symbol: str) -> list[dict[str, Any]]:
    """GET /stock/insider-sentiment — monthly MSPR (Monthly Share Purchase Ratio)."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    from_date = (datetime.utcnow() - timedelta(days=90)).strftime("%Y-%m-%d")
    to_date = datetime.utcnow().strftime("%Y-%m-%d")
    key = ("insider_sentiment", f"{sym}:{from_date}")
    cached = _get_cached(key)
    if isinstance(cached, list):
        return cached
    data = _fetch_json("/stock/insider-sentiment", {"symbol": sym, "from": from_date, "to": to_date})
    if not isinstance(data, dict):
        return []
    rows = data.get("data") or []
    if not isinstance(rows, list):
        return []
    _set_cached(key, rows)
    return rows


def get_earnings_calendar(symbol: str) -> list[dict[str, Any]]:
    """GET /calendar/earnings — upcoming earnings dates for a symbol.

    Phase 6.0a fix: Finnhub's `/calendar/earnings?symbol=X` returns an
    empty list when no date range is supplied. Pass `from=today` and
    `to=today+90d` to get the actual upcoming-earnings rows. Without
    these params, the entire `refresh_earnings_calendar` job silently
    produced 0 future rows across the universe.
    """
    from datetime import date as _date, timedelta as _td

    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    key = ("earnings_calendar", sym)
    cached = _get_cached(key)
    if isinstance(cached, list):
        return cached
    today = _date.today()
    end = today + _td(days=90)
    data = _fetch_json("/calendar/earnings", {
        "symbol": sym,
        "from": today.isoformat(),
        "to": end.isoformat(),
    })
    if not isinstance(data, dict):
        return []
    rows = data.get("earningsCalendar") or []
    if not isinstance(rows, list):
        return []
    _set_cached(key, rows)
    return rows


def get_basic_financials(symbol: str) -> dict[str, Any] | None:
    """GET /stock/metric?metric=all — basic financial metrics (forward PE, EV/EBITDA, etc.).

    Returns the ``metric`` sub-dict on success, or *None* on any failure.
    Free-tier friendly — no premium endpoint required.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    key = ("basic_financials", sym)
    cached = _get_cached(key)
    if cached:
        return cached
    data = _fetch_json("/stock/metric", {"symbol": sym, "metric": "all"})
    if not isinstance(data, dict):
        return None
    metrics = data.get("metric")
    if not isinstance(metrics, dict):
        return None
    _set_cached(key, metrics)
    return metrics


def search_symbol(query: str, limit: int = 8) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    key = ("search", q.lower())
    cached = _get_cached(key)
    if isinstance(cached, dict) and isinstance(cached.get("result"), list):
        return list(cached.get("result"))[: max(1, int(limit))]
    data = _fetch_json("/search", {"q": q})
    if not isinstance(data, dict):
        return []
    results = data.get("result")
    if not isinstance(results, list):
        return []
    _set_cached(key, {"result": results})
    return list(results)[: max(1, int(limit))]
