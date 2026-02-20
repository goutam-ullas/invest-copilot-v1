# app/integrations/stooq.py
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import csv
import io
import requests

_BASE_URL = "https://stooq.com/q/l/"
_HISTORY_URL = "https://stooq.com/q/d/l/"


def _format_symbol(symbol: str) -> str:
    sym = (symbol or "").strip().lower()
    if not sym:
        return ""
    if "." in sym:
        return sym
    return f"{sym}.us"


def get_latest_quote(symbol: str) -> dict[str, Any] | None:
    sym = _format_symbol(symbol)
    if not sym:
        return None
    params = {
        "s": sym,
        "f": "sd2t2ohlcv",
        "h": "1",
        "e": "csv",
    }
    try:
        r = requests.get(_BASE_URL, params=params, timeout=8)
    except Exception:
        return None
    if r.status_code >= 400:
        return None
    text = r.text or ""
    if "No data" in text or "error" in text.lower():
        return None
    try:
        reader = csv.DictReader(io.StringIO(text))
        row = next(reader, None)
    except Exception:
        return None
    if not row:
        return None
    return row


def get_daily_history(symbol: str) -> list[dict[str, Any]]:
    sym = _format_symbol(symbol)
    if not sym:
        return []
    params = {
        "s": sym,
        "i": "d",
    }
    try:
        r = requests.get(_HISTORY_URL, params=params, timeout=10)
    except Exception:
        return []
    if r.status_code >= 400:
        return []
    text = r.text or ""
    if "No data" in text or "error" in text.lower():
        return []
    try:
        reader = csv.DictReader(io.StringIO(text))
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    for row in reader:
        if not isinstance(row, dict):
            continue
        raw_date = str(row.get("Date") or "").strip()
        raw_close = row.get("Close")
        if not raw_date or raw_close in (None, ""):
            continue
        try:
            dt = datetime.strptime(raw_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            close = float(raw_close)
        except Exception:
            continue
        rec: dict[str, Any] = {"ts": dt.isoformat(), "close": close}
        raw_vol = row.get("Volume")
        try:
            if raw_vol not in (None, ""):
                rec["volume"] = float(raw_vol)
        except Exception:
            pass
        out.append(rec)
    return out
