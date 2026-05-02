# app/engines/industry_sources/eia_client.py
"""EIA (US Energy Information Administration) v2 API client.

Pulls oil/gas/electricity demand+supply forecasts from the
short-term energy outlook. Free, no key strictly required for v2
short-term outlook endpoints (rate-limited without).

Used by industry_outlook for Energy and Utilities industry groups.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import requests

log = logging.getLogger(__name__)

EIA_API_KEY = os.getenv("EIA_API_KEY", "")
EIA_BASE_URL = os.getenv("EIA_BASE_URL", "https://api.eia.gov/v2")


def fetch_short_term_outlook(
    series_id: str,
    *,
    api_key: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Fetch a STEO series. `series_id` is the EIA seriesId (e.g. WTIPUUS).

    Returns:
        {"ok": bool, "series_id": str, "rows": [{"period", "value", "unit"}], "reason": str}
    """
    key = api_key if api_key is not None else EIA_API_KEY
    try:
        params: dict[str, Any] = {"facets[seriesId][]": series_id}
        if key:
            params["api_key"] = key
        url = f"{EIA_BASE_URL}/steo/data/"
        resp = requests.get(url, params=params, timeout=timeout)
        if resp.status_code != 200:
            log.warning("eia_client: %s -> http %d", series_id, resp.status_code)
            return {"ok": False, "series_id": series_id, "rows": [], "reason": f"http_{resp.status_code}"}
        try:
            data = resp.json() or {}
        except Exception as e:
            return {"ok": False, "series_id": series_id, "rows": [], "reason": f"bad_json:{e}"}
        response_obj = data.get("response") or {}
        records = response_obj.get("data") or []
        rows: list[dict[str, Any]] = []
        for rec in records:
            try:
                rows.append({
                    "period": rec.get("period"),
                    "value": float(rec.get("value")) if rec.get("value") is not None else None,
                    "unit": rec.get("unit") or rec.get("units"),
                })
            except (TypeError, ValueError):
                continue
        return {"ok": True, "series_id": series_id, "rows": rows, "reason": ""}
    except Exception as e:
        log.warning("eia_client fetch %s failed: %s", series_id, e)
        return {"ok": False, "series_id": series_id, "rows": [], "reason": str(e)}


# Convenience wrappers — pre-canned EIA series identifiers commonly needed
# for industry-outlook synthesis. Callers can also pass a raw series_id.

def fetch_oil_outlook(*, api_key: str | None = None) -> dict[str, Any]:
    """WTI spot price + total US petroleum demand."""
    out = {"ok": True, "series": {}}
    for sid in ("WTIPUUS", "PAPR_NA"):
        r = fetch_short_term_outlook(sid, api_key=api_key)
        out["series"][sid] = r
        if not r.get("ok"):
            out["ok"] = False
    return out


def fetch_natgas_outlook(*, api_key: str | None = None) -> dict[str, Any]:
    """Henry Hub spot + total US natural gas consumption."""
    out = {"ok": True, "series": {}}
    for sid in ("NGHHUUS", "NGTCPUS"):
        r = fetch_short_term_outlook(sid, api_key=api_key)
        out["series"][sid] = r
        if not r.get("ok"):
            out["ok"] = False
    return out


def fetch_electricity_outlook(*, api_key: str | None = None) -> dict[str, Any]:
    """Total US electricity generation forecast."""
    out = {"ok": True, "series": {}}
    for sid in ("GEPGEN_US",):
        r = fetch_short_term_outlook(sid, api_key=api_key)
        out["series"][sid] = r
        if not r.get("ok"):
            out["ok"] = False
    return out
