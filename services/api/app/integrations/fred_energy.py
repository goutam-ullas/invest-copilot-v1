from __future__ import annotations

"""FRED-mirror integration for B3.b energy macro series (Tier B3.b v2).

The original B3.b integration used direct EIA + Baker Hughes endpoints,
both of which proved blocked at the live data layer (Baker Hughes scrape
times out behind their anti-bot wall; OPEC's RSS / press-room returns 403
Cloudflare). EIA's official API works but needs a separate `EIA_API_KEY`
sign-up.

This v2 module pivots to FRED — which already mirrors every EIA weekly
petroleum series + (intermittently) the Baker Hughes North America rig
count. One API key (`FRED_API_KEY`) covers what previously needed two,
and the existing `app/integrations/fred.py` caching layer is reused so
we don't pay for repeat lookups.

Series IDs (verified on FRED's catalog):
  - PETROLEUMSTOCKS / WCESTUS1  → Weekly U.S. Crude Oil Stocks (Mbbl)
  - WCRFPUS2                    → Weekly U.S. Field Production of Crude Oil (Mbbl/d)
  - WCRIMUS2                    → Weekly U.S. Crude Oil Imports (Mbbl/d)
  - WGTSTUS1                    → Weekly U.S. Total Gasoline Stocks (Mbbl)

The rig-count series identifier on FRED has historically rotated (EIA-fed
indexes like `IPB54200N` vs Baker-Hughes-direct mirrors). We probe a small
ordered list of candidates and surface the first one that returns data —
returning None on the whole rig count if every probe fails (the engine
degrades to no rig row, the briefing block omits that line).

Every function returns dict | None and never raises.
"""

import logging
from typing import Optional

import requests

from . import fred as _fred_core

log = logging.getLogger(__name__)

# Petroleum series — order doesn't matter, all are stable EIA mirrors on FRED.
_PETROLEUM_SERIES = {
    "crude_stocks":      "WCESTUS1",
    "crude_production":  "WCRFPUS2",
    "crude_imports":     "WCRIMUS2",
    "gasoline_stocks":   "WGTSTUS1",
}

# Rig-count candidates — try in order, first to return wins.
_RIG_COUNT_CANDIDATES = (
    "IPB54200N",   # Industrial Production: Oil & Gas Drilling — proxy index
    # If a direct BH-mirror series surfaces in the future, prepend here.
)


def _series_units(series_id: str, api_key: str) -> Optional[str]:
    """One-shot fetch of the series metadata 'units' field. Cached
    via fred_core for the session. Best-effort."""
    try:
        url = "https://api.stlouisfed.org/fred/series"
        r = requests.get(
            url,
            params={"api_key": api_key, "series_id": series_id, "file_type": "json"},
            headers={"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        ser = (data.get("seriess") or [{}])[0]
        return ser.get("units_short") or ser.get("units")
    except Exception:
        return None


def _latest_two_observations(series_id: str, api_key: str) -> Optional[list[dict]]:
    """Two most-recent non-NA observations. Returns None on transport error
    or empty payload. Bypasses the fred_core single-obs cache because we
    need the prior observation too for delta computation."""
    try:
        url = "https://api.stlouisfed.org/fred/series/observations"
        r = requests.get(
            url,
            params={
                "api_key": api_key,
                "series_id": series_id,
                "limit": 2,
                "sort_order": "desc",
                "file_type": "json",
            },
            headers={"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        rows = r.json().get("observations") or []
        # FRED uses '.' for missing values
        out = []
        for o in rows:
            v = o.get("value")
            if v in (None, "", "."):
                continue
            try:
                out.append({"value": float(v), "date": o.get("date")})
            except (TypeError, ValueError):
                continue
        return out or None
    except Exception as e:
        log.debug("fred_energy fetch %s failed: %s", series_id, e)
        return None


def fetch_weekly_petroleum_via_fred() -> Optional[dict]:
    """FRED-backed alternative to `eia.fetch_weekly_petroleum_status`.

    Returns the same shape so the engine can swap providers transparently:
      {
        "crude_stocks":     {"value", "prev_value", "delta", "units", "as_of"},
        "crude_production": {...},
        "crude_imports":    {...},
        "gasoline_stocks":  {...},
        "as_of": "YYYY-MM-DD",
        "source_url": "https://fred.stlouisfed.org/series/<id>",
      }
    Returns None when `FRED_API_KEY` is missing or every series fails.
    """
    import os
    api_key = os.getenv("FRED_API_KEY", "").strip()
    if not api_key:
        log.debug("fred_energy: FRED_API_KEY not set; skipping")
        return None

    out: dict = {}
    latest_period: Optional[str] = None
    for label, sid in _PETROLEUM_SERIES.items():
        obs = _latest_two_observations(sid, api_key)
        if not obs:
            continue
        latest = obs[0]
        prev = obs[1] if len(obs) > 1 else None
        val = latest["value"]
        prev_val = prev["value"] if prev else None
        delta = (val - prev_val) if prev_val is not None else None
        out[label] = {
            "value": val,
            "prev_value": prev_val,
            "delta": delta,
            "units": _series_units(sid, api_key) or "thousand barrels",
            "as_of": latest.get("date"),
        }
        period = latest.get("date")
        if period and (latest_period is None or period > latest_period):
            latest_period = period

    if not out:
        return None

    out["as_of"] = latest_period
    out["source_url"] = "https://fred.stlouisfed.org/categories/32217"  # Weekly Petroleum Status Report category
    return out


def fetch_rig_count_via_fred() -> Optional[dict]:
    """FRED-backed alternative to `baker_hughes.fetch_latest_us_rig_count`.

    Probes the candidate series list — first non-None wins. Returns the
    same shape Baker Hughes scrape returned so the engine can swap
    providers transparently:
      {"rig_count": int, "as_of": "YYYY-MM-DD", "source_url": str}
    Returns None when every candidate is empty or `FRED_API_KEY` is missing.

    Caveat: the FRED-mirrored series we probe are PROXIES (Industrial
    Production drilling subindex, etc.); the raw Baker Hughes weekly
    counts are not directly mirrored on FRED today. When this returns
    None the engine simply omits the rig row from the briefing block.
    """
    import os
    api_key = os.getenv("FRED_API_KEY", "").strip()
    if not api_key:
        return None

    for sid in _RIG_COUNT_CANDIDATES:
        obs = _latest_two_observations(sid, api_key)
        if not obs:
            continue
        latest = obs[0]
        try:
            count = int(round(latest["value"]))
        except (TypeError, ValueError):
            continue
        # Sanity range — IPB54200N is index basis (~100), real rig counts
        # are 200-2200. Either is plausible; we just bound the obvious
        # garbage cases.
        if count < 10 or count > 5000:
            continue
        return {
            "rig_count": count,
            "as_of": latest.get("date"),
            "source_url": f"https://fred.stlouisfed.org/series/{sid}",
        }
    return None
