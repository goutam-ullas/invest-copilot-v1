"""company_profile — cached company business descriptions.

Per-symbol cache of company profile data (business description, sector,
industry, CEO, website, employees, market cap) sourced from FMP
`/stable/profile`. Surfaced in the frontend "what is this company" hover
explainer on Opportunity cards so users get a plain-English introduction to
a company they don't recognise.

Demand-driven + freshness-aware (CLAUDE.md design principles): the profile is
fetched from FMP only on first request (or when the cached row is older than
COMPANY_PROFILE_TTL_DAYS), then served from the cache. Never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

COMPANY_PROFILE_ENABLED = os.getenv("COMPANY_PROFILE_ENABLED", "1").lower() in ("1", "true", "yes")
COMPANY_PROFILE_TTL_DAYS = int(os.getenv("COMPANY_PROFILE_TTL_DAYS", "30"))

_COLUMNS = (
    "symbol", "region", "name", "description", "sector", "industry",
    "ceo", "website", "country", "employees", "market_cap", "image_url",
)


def _row_to_dict(row) -> dict:
    m = dict(row._mapping)
    return {
        "symbol": m.get("symbol"),
        "region": m.get("region"),
        "name": m.get("name"),
        "description": m.get("description"),
        "sector": m.get("sector"),
        "industry": m.get("industry"),
        "ceo": m.get("ceo"),
        "website": m.get("website"),
        "country": m.get("country"),
        "employees": m.get("employees"),
        "market_cap": m.get("market_cap"),
        "image_url": m.get("image_url"),
    }


def _is_fresh(updated_at) -> bool:
    if not updated_at:
        return False
    try:
        if isinstance(updated_at, str):
            ts = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        else:
            ts = updated_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - ts) < timedelta(days=COMPANY_PROFILE_TTL_DAYS)
    except Exception:
        return False


def _to_int(value) -> int | None:
    try:
        if value in (None, ""):
            return None
        return int(float(value))
    except Exception:
        return None


def _to_float(value) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except Exception:
        return None


def _fetch_from_fmp(symbol: str) -> dict | None:
    """Pull a fresh profile from FMP. Returns normalised dict or None."""
    try:
        from ..integrations import fmp
        raw = fmp.get_company_profile(symbol)
    except Exception as e:
        log.warning("company_profile FMP fetch failed for %s: %s", symbol, e)
        return None
    if not isinstance(raw, dict) or not raw:
        return None
    desc = (raw.get("description") or "").strip() or None
    return {
        "name": (raw.get("companyName") or raw.get("name") or "").strip() or None,
        "description": desc,
        "sector": (raw.get("sector") or "").strip() or None,
        "industry": (raw.get("industry") or "").strip() or None,
        "ceo": (raw.get("ceo") or "").strip() or None,
        "website": (raw.get("website") or "").strip() or None,
        "country": (raw.get("country") or "").strip() or None,
        "employees": _to_int(raw.get("fullTimeEmployees")),
        "market_cap": _to_float(raw.get("marketCap") or raw.get("mktCap")),
        "image_url": (raw.get("image") or "").strip() or None,
    }


def _persist(symbol: str, region: str, profile: dict) -> None:
    eng = get_engine()
    now = datetime.now(timezone.utc)
    params = {
        "symbol": symbol, "region": region,
        "name": profile.get("name"),
        "description": profile.get("description"),
        "sector": profile.get("sector"),
        "industry": profile.get("industry"),
        "ceo": profile.get("ceo"),
        "website": profile.get("website"),
        "country": profile.get("country"),
        "employees": profile.get("employees"),
        "market_cap": profile.get("market_cap"),
        "image_url": profile.get("image_url"),
        "now": now,
    }
    with eng.begin() as conn:
        conn.execute(
            text("DELETE FROM company_profiles WHERE symbol = :symbol AND region = :region"),
            {"symbol": symbol, "region": region},
        )
        conn.execute(text("""
            INSERT INTO company_profiles
                (symbol, region, name, description, sector, industry, ceo,
                 website, country, employees, market_cap, image_url, source,
                 created_at, updated_at)
            VALUES
                (:symbol, :region, :name, :description, :sector, :industry, :ceo,
                 :website, :country, :employees, :market_cap, :image_url, 'fmp',
                 :now, :now)
        """), params)


def fetch_company_profile(symbol: str, region: str = "us") -> dict | None:
    """
    Return a cached/fresh company profile for a symbol, or None if unavailable.

    Reads the cache first; only calls FMP when the row is missing or stale.
    Falls back to a stale cached row if a refresh fails. Never raises.
    """
    if not COMPANY_PROFILE_ENABLED:
        return None
    symbol = (symbol or "").upper().strip()
    if not symbol:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT symbol, region, name, description, sector, industry,
                       ceo, website, country, employees, market_cap, image_url, updated_at
                FROM company_profiles
                WHERE symbol = :symbol AND region = :region
                LIMIT 1
            """), {"symbol": symbol, "region": region}).fetchone()

        if row is not None and _is_fresh(dict(row._mapping).get("updated_at")):
            return _row_to_dict(row)

        # Missing or stale → try a fresh pull from FMP.
        fresh = _fetch_from_fmp(symbol)
        if fresh:
            try:
                _persist(symbol, region, fresh)
            except Exception as e:
                log.warning("company_profile persist failed for %s: %s", symbol, e)
            return {"symbol": symbol, "region": region, **fresh}

        # Refresh failed — serve a stale row if we have one.
        if row is not None:
            return _row_to_dict(row)
        return None
    except Exception as e:
        log.warning("fetch_company_profile(%s) failed: %s", symbol, e)
        return None
