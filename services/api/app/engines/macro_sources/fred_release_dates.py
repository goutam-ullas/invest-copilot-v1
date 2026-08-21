# app/engines/macro_sources/fred_release_dates.py
"""Real publication dates for FRED series that are PROJECTIONS, not measurements.

WHY THIS EXISTS
    The country mirrors stamp `published_at = observation_date + documented_lag`,
    which is the correct approximation for a backward-looking measurement: the
    BLS publishes March unemployment in April, so a fixed lag is a faithful — and
    conservative — stand-in for the release date.

    It is NOT correct for a projection. CBO's potential-GDP series (`GDPPOT`)
    publishes a full history AND a ten-year forward path in every release, and it
    REVISES that history roughly twice a year. Stamping it with a zero lag, as the
    ingest did until 2026-08-21, produced `published_at == date` for all 352 rows,
    so a PIT read at any historical anchor returned today's revised estimate as if
    it had been available in real time. That is a lookahead leak, and it is what
    put the series in `layer1_states.PIT_QUARANTINE`.

    ALFRED — FRED's archival service — keeps the real vintage dates. This module
    resolves, per observation date, the FIRST vintage in which that observation
    appeared. That date is the honest `published_at`.

THE ARCHIVE FLOOR IS A REAL LIMIT, AND IS REPORTED
    ALFRED's GDPPOT archive begins 1991-01-30. Observations already present in
    that first vintage (1949Q1 onward) cannot be dated more precisely, so they all
    take the floor date. That is the earliest date we can PROVE the value was
    available; it is deliberately conservative, and it means pre-1991 history is
    invisible to anchors before 1991-01-30 rather than fabricated into existence.
    `first_release_dates()` returns the floor and how many observations sit on it
    so a caller can report the limit instead of discovering it later.

WHAT THIS DOES NOT FIX
    Only the DATE is made point-in-time here; the VALUE stored in
    `macro_country_series` remains the current vintage. See the residual-error
    note in `layer1_states.PROJECTION_SERIES` — the short version is that fixing
    the value for this series alone would make things WORSE, because GDPPOT is
    rebased (1990Q1 potential reads 4,146.6 in the 1991 vintage and 9,885.5 in the
    2026 one) and its consumer divides it into a current-vintage `gdp_real`.

RELATION TO app/fund_policy/fred_vintages.py
    That module also talks to ALFRED, but it persists sealed, content-hashed
    canonical vintage rows into the fund research profile tables. This one only
    answers "when did this observation first exist", for the macro spine. Kept
    separate so the sealed fund subsystem is not on the ingest path.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import requests

log = logging.getLogger(__name__)

FRED_BASE_URL = "https://api.stlouisfed.org/fred"

# ALFRED refuses a vintage query whose real-time window contains no vintage, so
# every call is made over the widest window the API accepts.
_RT_START = "1776-07-04"
_RT_END = "9999-12-31"

# output_type=2 returns one column per requested vintage; chunked to keep any
# single response small. 60 vintages for GDPPOT -> 3 calls.
_VINTAGE_CHUNK = 20
_TIMEOUT = 60.0


def _api_key() -> str:
    key = os.getenv("FRED_API_KEY", "").strip()
    if key:
        return key
    try:
        from ...core.config import settings
        return str(getattr(settings, "FRED_API_KEY", "") or "").strip()
    except Exception:
        return ""


def _get(path: str, params: dict[str, Any], key: str) -> dict[str, Any] | None:
    try:
        resp = requests.get(
            f"{FRED_BASE_URL}/{path}",
            params={**params, "api_key": key, "file_type": "json"},
            timeout=_TIMEOUT,
        )
    except Exception as e:
        log.warning("fred_release_dates: %s request failed: %s", path, e)
        return None
    if resp.status_code != 200:
        log.warning("fred_release_dates: %s returned HTTP %s", path, resp.status_code)
        return None
    try:
        payload = resp.json()
    except ValueError:
        log.warning("fred_release_dates: %s returned non-JSON", path)
        return None
    if payload.get("error_code"):
        log.warning("fred_release_dates: %s error %s: %s",
                    path, payload["error_code"], payload.get("error_message", ""))
        return None
    return payload


def vintage_dates(fred_id: str) -> list[str] | None:
    """Every ALFRED vintage date for a series, ascending. None on any failure."""
    key = _api_key()
    if not key:
        log.warning("fred_release_dates: FRED_API_KEY is not set; cannot date %s", fred_id)
        return None
    payload = _get("series/vintagedates",
                   {"series_id": fred_id, "realtime_start": _RT_START, "realtime_end": _RT_END},
                   key)
    if not payload:
        return None
    dates = [str(d) for d in payload.get("vintage_dates") or [] if len(str(d)) == 10]
    return sorted(dates) or None


def first_release_dates(fred_id: str) -> dict[str, Any] | None:
    """Map each observation date to the date it FIRST appeared in an ALFRED vintage.

    Returns {"fred_id", "released": {obs_date -> release_date}, "archive_floor",
    "floor_count", "vintage_count"} — or None if the release dates could not be
    established. None means the caller MUST NOT fall back to a lag; a projection
    stamped with a lag is the defect this module exists to remove.
    """
    key = _api_key()
    if not key:
        return None
    vintages = vintage_dates(fred_id)
    if not vintages:
        return None

    released: dict[str, str] = {}
    prefix = f"{fred_id}_"
    for i in range(0, len(vintages), _VINTAGE_CHUNK):
        chunk = vintages[i:i + _VINTAGE_CHUNK]
        payload = _get(
            "series/observations",
            # NB: ALFRED rejects realtime_start/end when vintage_dates is given.
            {"series_id": fred_id, "output_type": 2, "vintage_dates": ",".join(chunk)},
            key,
        )
        if payload is None:
            # A partial matrix would silently over-state availability for every
            # observation whose true first vintage sits in the missing chunk.
            log.warning("fred_release_dates: %s vintage chunk %s failed; aborting", fred_id, i)
            return None
        for obs in payload.get("observations") or []:
            obs_date = str(obs.get("date") or "")
            if len(obs_date) != 10:
                continue
            for col, raw in obs.items():
                if not str(col).startswith(prefix) or raw in (None, "", "."):
                    continue
                compact = str(col)[len(prefix):]
                if len(compact) != 8 or not compact.isdigit():
                    continue
                try:
                    float(raw)
                except (TypeError, ValueError):
                    continue
                rel = f"{compact[:4]}-{compact[4:6]}-{compact[6:]}"
                prev = released.get(obs_date)
                if prev is None or rel < prev:
                    released[obs_date] = rel

    if not released:
        log.warning("fred_release_dates: %s produced no dated observations", fred_id)
        return None

    floor = vintages[0]
    return {
        "fred_id": fred_id,
        "released": released,
        "archive_floor": floor,
        "floor_count": sum(1 for r in released.values() if r == floor),
        "vintage_count": len(vintages),
    }
