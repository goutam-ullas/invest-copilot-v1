"""FRED (St. Louis Fed) REST API client.

Wraps https://api.stlouisfed.org/fred/series/observations for the
macro outlook engine. Free API; key required.

Series consumed by the orchestrator:
- GDPC1   (real GDP, quarterly, level)
- CPIAUCSL (CPI, monthly, index)
- PCEPI   (PCE chain price index, monthly)
- UNRATE  (civilian unemployment rate, monthly, %)
- DFF     (effective fed funds rate, daily, %)
- DGS10   (10Y Treasury, daily, %)
- DGS3MO  (3M Treasury, daily, %)
- STLFSI4 (St. Louis Fed Financial Stress Index, weekly — replaces
  the retired USSLIND)

The client never raises; on any failure it returns
`{"ok": False, "reason": "...", "observations": []}`.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

FRED_BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_REQUEST_TIMEOUT = float(os.getenv("FRED_REQUEST_TIMEOUT", "20.0"))


def fetch_series(
    series_id: str,
    *,
    start_date: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Fetch observations for a single FRED series.

    Returns:
        {
            "ok": bool,
            "series_id": str,
            "observations": [{"date": "YYYY-MM-DD", "value": float}, ...],
            "reason": str (only when ok=False),
        }

    Filters out FRED's "." sentinel for missing observations and any
    non-numeric values.
    """
    key = api_key if api_key is not None else os.getenv("FRED_API_KEY", "")
    if not key:
        return {
            "ok": False,
            "series_id": series_id,
            "observations": [],
            "reason": "fred_api_key_missing",
        }

    params: dict[str, str] = {
        "series_id": series_id,
        "api_key": key,
        "file_type": "json",
    }
    if start_date:
        params["observation_start"] = start_date

    try:
        import requests  # local import keeps test boot light

        resp = requests.get(
            FRED_BASE_URL, params=params, timeout=FRED_REQUEST_TIMEOUT
        )
    except Exception as e:
        log.warning("fred_client(%s) request failed: %s", series_id, e)
        return {
            "ok": False,
            "series_id": series_id,
            "observations": [],
            "reason": f"request_error:{e}",
        }

    if resp.status_code != 200:
        log.warning(
            "fred_client(%s) http %s: %s",
            series_id,
            resp.status_code,
            (resp.text or "")[:200],
        )
        return {
            "ok": False,
            "series_id": series_id,
            "observations": [],
            "reason": f"http_{resp.status_code}",
        }

    try:
        payload = resp.json()
    except Exception as e:
        log.warning("fred_client(%s) bad json: %s", series_id, e)
        return {
            "ok": False,
            "series_id": series_id,
            "observations": [],
            "reason": "bad_json",
        }

    raw = payload.get("observations") or []
    cleaned: list[dict[str, Any]] = []
    for row in raw:
        date = (row.get("date") or "").strip()
        raw_v = (row.get("value") or "").strip()
        if not date or raw_v in ("", "."):
            continue
        try:
            v = float(raw_v)
        except (TypeError, ValueError):
            continue
        cleaned.append({"date": date, "value": v})

    return {
        "ok": True,
        "series_id": series_id,
        "observations": cleaned,
    }
