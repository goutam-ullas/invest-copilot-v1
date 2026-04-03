"""
FX rate cache — fetch and cache forex rates for international holdings.

Rates are cached in the `fx_rates` table with a 1-hour TTL.
Falls back to hardcoded static rates if FMP is unavailable.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

FX_CACHE_TTL_SECONDS = int(os.getenv("FX_CACHE_TTL_SECONDS", "3600"))  # 1 hour

# Static fallback rates (updated periodically, used when FMP is unavailable)
_STATIC_RATES: dict[str, float] = {
    "GBPUSD": 1.27,
    "EURUSD": 1.09,
    "JPYUSD": 0.0067,   # 1 JPY ≈ 0.0067 USD
    "HKDUSD": 0.128,
    "SGDUSD": 0.75,
}

# In-process cache to avoid DB hits on every call
_mem_cache: dict[str, tuple[float, float]] = {}  # pair → (rate, timestamp)
_MEM_CACHE_TTL = 300  # 5 minutes


def _table_exists(conn, table_name: str) -> bool:
    try:
        if conn.engine.dialect.name == "sqlite":
            r = conn.execute(text(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=:n"
            ), {"n": table_name}).fetchone()
        else:
            r = conn.execute(text(
                "SELECT 1 FROM information_schema.tables WHERE table_name=:n"
            ), {"n": table_name}).fetchone()
        return r is not None
    except Exception:
        return False


def get_fx_rate(from_currency: str, to_currency: str = "USD") -> float | None:
    """Get FX rate for converting from_currency to to_currency.

    Returns the rate (1 unit of from_currency = rate units of to_currency).
    Uses in-memory cache → DB cache → FMP API → static fallback.
    """
    if from_currency.upper() == to_currency.upper():
        return 1.0

    pair = f"{from_currency.upper()}{to_currency.upper()}"

    # 1. In-memory cache
    now = time.monotonic()
    cached = _mem_cache.get(pair)
    if cached and (now - cached[1]) < _MEM_CACHE_TTL:
        return cached[0]

    # 2. DB cache
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if _table_exists(conn, "fx_rates"):
                row = conn.execute(text("""
                    SELECT rate, fetched_at FROM fx_rates WHERE pair = :pair
                """), {"pair": pair}).fetchone()
                if row:
                    rate, fetched_at = row[0], row[1]
                    # Check TTL
                    if fetched_at:
                        if isinstance(fetched_at, str):
                            try:
                                fetched_dt = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
                            except Exception:
                                fetched_dt = None
                        else:
                            fetched_dt = fetched_at
                        if fetched_dt:
                            age_seconds = (datetime.now(timezone.utc) - fetched_dt.replace(tzinfo=timezone.utc)).total_seconds()
                            if age_seconds < FX_CACHE_TTL_SECONDS:
                                _mem_cache[pair] = (rate, now)
                                return rate
    except Exception as e:
        log.debug("fx_rates DB cache read failed: %s", e)

    # 3. FMP API
    rate = _fetch_fx_rate_from_fmp(from_currency.upper(), to_currency.upper())
    if rate is not None:
        _persist_fx_rate(pair, rate)
        _mem_cache[pair] = (rate, now)
        return rate

    # 4. Static fallback
    static = _STATIC_RATES.get(pair)
    if static:
        _mem_cache[pair] = (static, now)
        return static

    log.warning("no FX rate available for %s", pair)
    return None


def convert_to_usd(amount: float, from_currency: str) -> float | None:
    """Convert amount in from_currency to USD."""
    if from_currency.upper() == "USD":
        return amount
    rate = get_fx_rate(from_currency, "USD")
    if rate is None:
        return None
    return round(amount * rate, 2)


def convert_currency(amount: float, from_ccy: str, to_ccy: str) -> float | None:
    """Convert between any two supported currencies via USD cross-rate."""
    from_ccy = from_ccy.upper()
    to_ccy = to_ccy.upper()
    if from_ccy == to_ccy:
        return amount
    # Direct: from → USD → to
    usd_amount = convert_to_usd(amount, from_ccy)
    if usd_amount is None:
        return None
    if to_ccy == "USD":
        return usd_amount
    # USD → to_ccy: need inverse of (to_ccy → USD)
    to_usd_rate = get_fx_rate(to_ccy, "USD")
    if to_usd_rate is None or to_usd_rate == 0:
        return None
    return round(usd_amount / to_usd_rate, 2)


def _fetch_fx_rate_from_fmp(from_ccy: str, to_ccy: str) -> float | None:
    """Fetch live FX rate from FMP."""
    try:
        from ..integrations.fmp import _get
        data = _get("/forex", {"symbol": f"{from_ccy}{to_ccy}"})
        if isinstance(data, list) and data:
            return float(data[0].get("price") or data[0].get("bid") or 0) or None
        if isinstance(data, dict) and data.get("price"):
            return float(data["price"])
        return None
    except Exception as e:
        log.debug("FMP FX fetch failed for %s%s: %s", from_ccy, to_ccy, e)
        return None


def _persist_fx_rate(pair: str, rate: float) -> None:
    """Upsert rate into fx_rates table."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if not _table_exists(conn, "fx_rates"):
                return
            now = datetime.now(timezone.utc).isoformat()
            if conn.engine.dialect.name == "sqlite":
                conn.execute(text("""
                    INSERT OR REPLACE INTO fx_rates (pair, rate, fetched_at)
                    VALUES (:pair, :rate, :ts)
                """), {"pair": pair, "rate": rate, "ts": now})
            else:
                conn.execute(text("""
                    INSERT INTO fx_rates (pair, rate, fetched_at)
                    VALUES (:pair, :rate, :ts)
                    ON CONFLICT (pair) DO UPDATE SET rate = EXCLUDED.rate, fetched_at = EXCLUDED.fetched_at
                """), {"pair": pair, "rate": rate, "ts": now})
            conn.commit()
    except Exception as e:
        log.debug("fx_rates persist failed: %s", e)


def refresh_all_fx_rates() -> dict:
    """Refresh all supported currency rates. Called by scheduler."""
    from .exchange_registry import SUPPORTED_CURRENCIES
    results: dict[str, float | None] = {}
    for ccy in sorted(SUPPORTED_CURRENCIES):
        if ccy == "USD":
            continue
        pair = f"{ccy}USD"
        rate = _fetch_fx_rate_from_fmp(ccy, "USD")
        if rate is not None:
            _persist_fx_rate(pair, rate)
            _mem_cache[pair] = (rate, time.monotonic())
        results[pair] = rate
    return {"ok": True, "rates": results}
