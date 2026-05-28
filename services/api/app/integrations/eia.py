from __future__ import annotations

"""EIA Weekly Petroleum Status Report integration (Tier B3.b).

Pulls weekly U.S. crude oil + product stocks, production, and imports from
the U.S. Energy Information Administration's free v2 JSON API. Series:
  - PET.WCRSTUS1: Weekly U.S. Ending Stocks of Crude Oil (thousand barrels)
  - PET.WCRFPUS2: Weekly U.S. Field Production of Crude Oil (thousand b/d)
  - PET.WCRIM_US_2: Weekly U.S. Crude Oil Imports (thousand b/d)
  - PET.WGTSTUS1: Weekly U.S. Ending Stocks of Total Gasoline (thousand barrels)

Free API key (5,000 req/hr) at https://www.eia.gov/opendata/register.php.
Falls back to None when EIA_API_KEY isn't configured or the request fails;
the engine's downstream surface degrades gracefully.

Every function returns dict | None and never raises.
"""

import logging
import os
import time
from typing import Optional

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("EIA_TIMEOUT_SECONDS", "10"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}
_BASE = "https://api.eia.gov/v2/seriesid"

# Series we surface in the briefing. Stable IDs from the EIA opendata catalog.
# Crude stocks (PET.WCRSTUS1) is the most-watched weekly print; the others
# feed the secondary context lines.
_SERIES = {
    "crude_stocks":      "PET.WCESTUS1",  # Weekly U.S. ending stocks of crude oil (Mbbl)
    "crude_production":  "PET.WCRFPUS2",  # Weekly U.S. field production crude oil (Mbbl/d)
    "crude_imports":     "PET.WCRIMUS2",  # Weekly U.S. crude oil imports (Mbbl/d)
    "gasoline_stocks":   "PET.WGTSTUS1",  # Weekly U.S. ending stocks of total gasoline (Mbbl)
}

# In-process cache keyed by series_id; refresh hourly (the series only updates
# Wednesdays at 10:30 ET so hourly is plenty).
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_TTL_SECS = 3600


def _cache_get(key: str) -> Optional[dict]:
    entry = _CACHE.get(key)
    if not entry:
        return None
    expires_at, value = entry
    if time.time() > expires_at:
        return None
    return value


def _cache_put(key: str, value: dict) -> None:
    _CACHE[key] = (time.time() + _CACHE_TTL_SECS, value)


def _fetch_series(series_id: str, api_key: str) -> Optional[dict]:
    """Fetch the latest two observations for a series (so we can compute the
    weekly delta). Returns dict {value, prev_value, delta, units, as_of} or
    None on failure."""
    cached = _cache_get(series_id)
    if cached is not None:
        return cached

    url = f"{_BASE}/{series_id}"
    params = {
        "api_key": api_key,
        "length": 2,
        "sort[0][column]": "period",
        "sort[0][direction]": "desc",
    }
    try:
        r = requests.get(url, params=params, headers=_UA, timeout=_TIMEOUT)
    except Exception as e:
        log.warning("eia fetch_series %s failed: %s", series_id, e)
        return None
    if r.status_code != 200:
        log.warning("eia non-200 for %s: %s", series_id, r.status_code)
        return None

    try:
        payload = r.json()
    except Exception:
        return None

    rows = (payload.get("response") or {}).get("data") or []
    if not rows:
        return None

    def _to_float(v) -> Optional[float]:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    latest = rows[0]
    prev = rows[1] if len(rows) > 1 else {}
    val = _to_float(latest.get("value"))
    prev_val = _to_float(prev.get("value")) if prev else None
    delta = None
    if val is not None and prev_val is not None:
        delta = val - prev_val

    out = {
        "value": val,
        "prev_value": prev_val,
        "delta": delta,
        "units": latest.get("units") or (payload.get("response") or {}).get("units"),
        "as_of": latest.get("period"),
    }
    _cache_put(series_id, out)
    return out


def fetch_weekly_petroleum_status() -> Optional[dict]:
    """Fetch the four weekly petroleum series and return a dict keyed by short
    label. Returns None when EIA_API_KEY is missing OR every series fails;
    returns a partial dict when some series resolve and others don't.

    Shape:
      {
        "crude_stocks":     {"value": 425000, "prev_value": ..., "delta": -2400,
                             "units": "thousand barrels", "as_of": "2026-05-23"},
        "crude_production": {...},
        ...
        "as_of": "2026-05-23",  # most-recent period across series
        "source_url": "https://www.eia.gov/petroleum/supply/weekly/",
      }
    """
    api_key = os.getenv("EIA_API_KEY", "").strip()
    if not api_key:
        log.debug("eia: EIA_API_KEY not configured; skipping")
        return None

    out: dict = {}
    latest_period: Optional[str] = None
    for label, sid in _SERIES.items():
        sig = _fetch_series(sid, api_key)
        if sig is None:
            continue
        out[label] = sig
        period = sig.get("as_of")
        if period and (latest_period is None or period > latest_period):
            latest_period = period

    if not out:
        return None

    out["as_of"] = latest_period
    out["source_url"] = "https://www.eia.gov/petroleum/supply/weekly/"
    return out
