"""IPO Calendar Engine — fetch, store, and query upcoming/recent IPOs.

Data source: FMP /ipo-calendar endpoint.
Refresh: daily via scheduler job.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine
from ..integrations import fmp as fmp_client

log = logging.getLogger(__name__)

IPO_ENGINE_ENABLED = settings.IPO_ENGINE_ENABLED
IPO_TRACKING_WINDOW_DAYS = settings.IPO_TRACKING_WINDOW_DAYS


def _now_utc() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _today() -> datetime:
    return datetime.now(tz=timezone.utc)


def _is_fabricated_terms(shares: int | None) -> bool:
    """FMP fabricates "upcoming" calendar entries for famous private companies
    (e.g. SpaceX → SPCX) with placeholder share counts like 555,555,555 and a
    bogus market cap (the $86B SpaceX bug, 2026-06-11). A real IPO never offers
    an all-identical-digit share count, so treat a large repdigit count as a
    fabricated entry. These names belong in the curated watchlist
    (last_private_valuation), not the live IPO calendar.
    """
    if not shares or shares <= 0:
        return False
    s = str(int(shares))
    return len(s) >= 6 and len(set(s)) == 1


# ---------------------------------------------------------------------------
# Refresh — fetch from FMP and upsert
# ---------------------------------------------------------------------------


def refresh_ipo_calendar(region: str = "us") -> dict[str, Any]:
    """Fetch IPO calendar from FMP for ±90 days and upsert into ipo_calendar."""
    if not IPO_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "ipo_engine_disabled"}

    try:
        today = _today()
        from_date = (today - timedelta(days=IPO_TRACKING_WINDOW_DAYS)).strftime("%Y-%m-%d")
        to_date = (today + timedelta(days=IPO_TRACKING_WINDOW_DAYS)).strftime("%Y-%m-%d")

        raw = fmp_client.get_ipo_calendar(from_date, to_date)
        if raw is None:
            return {"ok": False, "error": "fmp_ipo_calendar_returned_none"}

        eng = get_engine()
        upserted = 0
        with eng.connect() as conn:
            for row in raw:
                symbol = (row.get("symbol") or "").strip().upper()
                if not symbol:
                    continue

                ipo_date = row.get("date") or row.get("ipoDate")
                company_name = row.get("company") or row.get("companyName")
                exchange = row.get("exchange") or row.get("stockExchange")
                price_range = row.get("priceRange") or ""
                price_low, price_high = _parse_price_range(price_range)
                offer_price = _safe_float(row.get("price") or row.get("ipoPrice"))
                shares = _safe_int(row.get("shares") or row.get("sharesOffered") or row.get("numberOfShares"))
                total_raised = _safe_float(row.get("totalSharesValue"))
                market_cap = _safe_float(row.get("marketCap"))

                # Drop FMP's fabricated speculative entries (placeholder share
                # counts → bogus market cap, e.g. SpaceX/SPCX). They live in the
                # curated watchlist, not the live calendar.
                if _is_fabricated_terms(shares):
                    log.info("ipo_calendar: skipping fabricated FMP entry %s (placeholder shares=%s, mcap=%s)", symbol, shares, market_cap)
                    continue

                status = _determine_status(ipo_date, offer_price, today)

                if conn.engine.dialect.name == "sqlite":
                    conn.execute(text("""
                        INSERT INTO ipo_calendar (
                            symbol, company_name, region, exchange, ipo_date,
                            price_range_low, price_range_high, offer_price,
                            shares_offered, total_raised_usd, market_cap_at_ipo,
                            status, source, fetched_at
                        ) VALUES (
                            :sym, :name, :region, :exchange, :ipo_date,
                            :low, :high, :offer, :shares, :raised, :mcap,
                            :status, 'fmp', :now
                        )
                        ON CONFLICT(symbol, region) DO UPDATE SET
                            company_name = COALESCE(excluded.company_name, ipo_calendar.company_name),
                            exchange = COALESCE(excluded.exchange, ipo_calendar.exchange),
                            ipo_date = COALESCE(excluded.ipo_date, ipo_calendar.ipo_date),
                            price_range_low = COALESCE(excluded.price_range_low, ipo_calendar.price_range_low),
                            price_range_high = COALESCE(excluded.price_range_high, ipo_calendar.price_range_high),
                            offer_price = COALESCE(excluded.offer_price, ipo_calendar.offer_price),
                            shares_offered = COALESCE(excluded.shares_offered, ipo_calendar.shares_offered),
                            total_raised_usd = COALESCE(excluded.total_raised_usd, ipo_calendar.total_raised_usd),
                            market_cap_at_ipo = COALESCE(excluded.market_cap_at_ipo, ipo_calendar.market_cap_at_ipo),
                            status = excluded.status,
                            fetched_at = excluded.fetched_at
                    """), {
                        "sym": symbol, "name": company_name, "region": region,
                        "exchange": exchange, "ipo_date": ipo_date,
                        "low": price_low, "high": price_high, "offer": offer_price,
                        "shares": shares, "raised": total_raised, "mcap": market_cap,
                        "status": status, "now": _now_utc(),
                    })
                else:
                    conn.execute(text("""
                        INSERT INTO ipo_calendar (
                            symbol, company_name, region, exchange, ipo_date,
                            price_range_low, price_range_high, offer_price,
                            shares_offered, total_raised_usd, market_cap_at_ipo,
                            status, source, fetched_at
                        ) VALUES (
                            :sym, :name, :region, :exchange, :ipo_date,
                            :low, :high, :offer, :shares, :raised, :mcap,
                            :status, 'fmp', :now
                        )
                        ON CONFLICT (symbol, region) DO UPDATE SET
                            company_name = COALESCE(EXCLUDED.company_name, ipo_calendar.company_name),
                            exchange = COALESCE(EXCLUDED.exchange, ipo_calendar.exchange),
                            ipo_date = COALESCE(EXCLUDED.ipo_date, ipo_calendar.ipo_date),
                            price_range_low = COALESCE(EXCLUDED.price_range_low, ipo_calendar.price_range_low),
                            price_range_high = COALESCE(EXCLUDED.price_range_high, ipo_calendar.price_range_high),
                            offer_price = COALESCE(EXCLUDED.offer_price, ipo_calendar.offer_price),
                            shares_offered = COALESCE(EXCLUDED.shares_offered, ipo_calendar.shares_offered),
                            total_raised_usd = COALESCE(EXCLUDED.total_raised_usd, ipo_calendar.total_raised_usd),
                            market_cap_at_ipo = COALESCE(EXCLUDED.market_cap_at_ipo, ipo_calendar.market_cap_at_ipo),
                            status = EXCLUDED.status,
                            fetched_at = EXCLUDED.fetched_at
                    """), {
                        "sym": symbol, "name": company_name, "region": region,
                        "exchange": exchange, "ipo_date": ipo_date,
                        "low": price_low, "high": price_high, "offer": offer_price,
                        "shares": shares, "raised": total_raised, "mcap": market_cap,
                        "status": status, "now": _now_utc(),
                    })
                upserted += 1

            conn.commit()

        log.info("ipo_calendar: refreshed %d entries for region=%s", upserted, region)
        return {"ok": True, "count": upserted}

    except Exception as e:
        log.exception("ipo_calendar refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------


def get_upcoming_ipos(
    days_ahead: int = 90,
    region: str = "us",
) -> list[dict[str, Any]]:
    """Return IPOs expected within the next N days."""
    try:
        today = _today().strftime("%Y-%m-%d")
        cutoff = (_today() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT * FROM ipo_calendar
                WHERE region = :region
                  AND status IN ('upcoming', 'priced')
                  AND ipo_date >= :today
                  AND ipo_date <= :cutoff
                ORDER BY ipo_date ASC
            """), {"region": region, "today": today, "cutoff": cutoff}).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("get_upcoming_ipos failed: %s", e)
        return []


def get_recent_ipos(
    days_back: int = 90,
    region: str = "us",
) -> list[dict[str, Any]]:
    """Return IPOs that priced within the last N days (tracking window)."""
    try:
        today = _today().strftime("%Y-%m-%d")
        cutoff = (_today() - timedelta(days=days_back)).strftime("%Y-%m-%d")
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT * FROM ipo_calendar
                WHERE region = :region
                  AND status IN ('priced', 'trading')
                  AND ipo_date >= :cutoff
                  AND ipo_date < :today
                ORDER BY ipo_date DESC
            """), {"region": region, "today": today, "cutoff": cutoff}).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("get_recent_ipos failed: %s", e)
        return []


def get_ipo_info(symbol: str, region: str = "us") -> dict[str, Any] | None:
    """Return the IPO record for a single symbol, or None."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM ipo_calendar
                WHERE symbol = :sym AND region = :region
            """), {"sym": symbol.upper(), "region": region}).fetchone()
        return dict(row._mapping) if row else None
    except Exception as e:
        log.warning("get_ipo_info(%s) failed: %s", symbol, e)
        return None


def get_all_ipo_symbols(region: str = "us") -> list[str]:
    """Return all IPO symbols in the tracking window (upcoming + recent)."""
    try:
        cutoff = (_today() - timedelta(days=IPO_TRACKING_WINDOW_DAYS)).strftime("%Y-%m-%d")
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM ipo_calendar
                WHERE region = :region
                  AND status != 'withdrawn'
                  AND ipo_date >= :cutoff
            """), {"region": region, "cutoff": cutoff}).fetchall()
        return [r[0] for r in rows]
    except Exception as e:
        log.warning("get_all_ipo_symbols failed: %s", e)
        return []


def get_peer_ipo_comps(
    symbol: str,
    region: str = "us",
    max_peers: int = 5,
) -> list[dict[str, Any]]:
    """Find recent IPOs in the same sector for peer comparison."""
    try:
        info = get_ipo_info(symbol, region)
        if not info or not info.get("sector"):
            return []

        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT * FROM ipo_calendar
                WHERE region = :region
                  AND sector = :sector
                  AND symbol != :sym
                  AND status IN ('priced', 'trading')
                ORDER BY ipo_date DESC
                LIMIT :lim
            """), {
                "region": region,
                "sector": info["sector"],
                "sym": symbol.upper(),
                "lim": max_peers,
            }).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("get_peer_ipo_comps(%s) failed: %s", symbol, e)
        return []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_price_range(price_range: str) -> tuple[float | None, float | None]:
    """Parse FMP price range strings like '$14.00 - $16.00'."""
    if not price_range or "-" not in price_range:
        return None, None
    try:
        parts = price_range.replace("$", "").split("-")
        low = float(parts[0].strip())
        high = float(parts[1].strip())
        return low, high
    except (ValueError, IndexError):
        return None, None


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def _determine_status(
    ipo_date: str | None,
    offer_price: float | None,
    today: datetime,
) -> str:
    """Determine IPO status based on date and pricing data."""
    if not ipo_date:
        return "upcoming"
    try:
        dt = datetime.strptime(ipo_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return "upcoming"

    if dt > today:
        return "upcoming"
    if offer_price and (today - dt).days <= 1:
        return "priced"
    if (today - dt).days > 1:
        return "trading"
    return "upcoming"
