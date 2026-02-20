# app/integrations/alphavantage.py
from __future__ import annotations

from typing import Any

import requests

from ..core.config import settings

_BASE_URL = "https://www.alphavantage.co/query"


def _fetch_json(params: dict[str, Any]) -> dict[str, Any] | None:
    if not settings.ALPHAVANTAGE_API_KEY:
        return None
    params = {**params, "apikey": settings.ALPHAVANTAGE_API_KEY}
    try:
        r = requests.get(_BASE_URL, params=params, timeout=10)
    except Exception:
        return None
    if r.status_code >= 400:
        return None
    try:
        data = r.json()
    except Exception:
        return None
    if isinstance(data, dict):
        return data
    return None


def get_global_quote(symbol: str) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    data = _fetch_json({"function": "GLOBAL_QUOTE", "symbol": sym})
    if not data:
        return None
    quote = data.get("Global Quote")
    if isinstance(quote, dict):
        return quote
    return None
