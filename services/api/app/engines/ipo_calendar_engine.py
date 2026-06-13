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


# Curated market-cap overrides for IPOs where FMP's `marketCap` field is wrong.
# FMP reported SpaceX (SPCX) at $86.25B — that's ~the offering size, not the
# company's market cap. SpaceX listed 2026-06-12 at $135/share for a ~$1.77T
# valuation (the largest IPO ever, 555.6M shares raising $75B), so override
# FMP's bad value rather than dropping the (real) entry.
_MARKET_CAP_OVERRIDES: dict[str, float] = {
    "SPCX": 1_770_000_000_000.0,  # SpaceX — $1.77T at IPO
}

# --- Structural market-cap derivation tunables -------------------------------
# An IPO floats only a slice of the company. A public float above ~40% of the
# shares outstanding at the IPO is implausible and almost always means the
# "market cap" figure is actually the offering size (FMP's recurring SPCX bug:
# the $86.25B offering reported as the company's market cap). The guard rejects
# such values so they never reach the UI.
_IPO_MAX_PLAUSIBLE_FLOAT = float(os.getenv("IPO_MAX_PLAUSIBLE_FLOAT", "0.40"))
# Master switch for the derive+guard resolver. Default ON — strictly safer than
# raw FMP (it only ever rejects values it can prove are implausible).
_IPO_DERIVE_MARKET_CAP = os.getenv("IPO_DERIVE_MARKET_CAP", "1").lower() in ("1", "true", "yes")
# Prospectus-derived authoritative layer. OFF until an S-1 backfill confirms the
# new cap-table fields (offer_price + shares_outstanding_post_ipo) extract well.
_IPO_USE_PROSPECTUS_SHARES = os.getenv("IPO_USE_PROSPECTUS_SHARES", "0").lower() in ("1", "true", "yes")
# Days after listing before an IPO "graduates" to the standard public-ticker
# pipeline (live price × SEC shares outstanding). Set very high to disable.
_IPO_TRADING_GRADUATION_DAYS = int(os.getenv("IPO_TRADING_GRADUATION_DAYS", "30"))
# Sector backfill — FMP's IPO-calendar feed has no sector, so peer-IPO comps
# (which match on sector) found nothing. Each refresh enriches up to N missing
# sectors from FMP company profiles (FMP-profile only, no LLM).
_IPO_SECTOR_BACKFILL_ENABLED = os.getenv("IPO_SECTOR_BACKFILL_ENABLED", "1").lower() in ("1", "true", "yes")
_IPO_SECTOR_BACKFILL_PER_RUN = int(os.getenv("IPO_SECTOR_BACKFILL_PER_RUN", "40"))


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
                fmp_market_cap = _safe_float(row.get("marketCap"))

                # Structural market cap: derive from authoritative share counts
                # when possible, reject FMP values that fail a float-plausibility
                # guard, and fall back to the curated override only as a last
                # resort (see _resolve_ipo_market_cap).
                market_cap = _resolve_ipo_market_cap(
                    symbol=symbol,
                    region=region,
                    offer_price=offer_price,
                    shares_offered=shares,
                    fmp_market_cap=fmp_market_cap,
                )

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
        # Incrementally enrich missing sectors (the FMP calendar feed has none)
        # so peer-IPO comps can match. Capped to keep the daily refresh light.
        if _IPO_SECTOR_BACKFILL_ENABLED:
            try:
                bf = backfill_ipo_calendar_sectors(limit=_IPO_SECTOR_BACKFILL_PER_RUN, region=region)
                log.info("ipo_calendar: sector backfill %s", bf)
            except Exception as e:
                log.warning("ipo_calendar: sector backfill failed: %s", e)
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
                  AND status IN ('priced', 'trading', 'graduated')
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


def backfill_ipo_calendar_sectors(limit: int = 200, region: str = "us") -> dict[str, Any]:
    """Populate ipo_calendar.sector from FMP company profiles.

    The FMP IPO-calendar feed carries no sector, so peer-IPO comps (which match
    on sector) found nothing calendar-wide. Backfill sector for entries missing
    it, most-recent first (FMP-profile only, no LLM). SPACs/ETFs without a
    profile are skipped. Never raises.
    """
    try:
        from ..integrations.fmp import get_company_profile
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol FROM ipo_calendar
                WHERE region = :region
                  AND status != 'withdrawn'
                  AND (sector IS NULL OR sector = '')
                ORDER BY ipo_date DESC
                LIMIT :lim
            """), {"region": region, "lim": limit}).fetchall()
        symbols = [r[0] for r in rows]
        updated = 0
        for sym in symbols:
            try:
                prof = get_company_profile(sym) or {}
                sector = (prof.get("sector") or "").strip()
                if not sector:
                    continue
                eng2 = get_engine()
                with eng2.begin() as conn:
                    conn.execute(text(
                        "UPDATE ipo_calendar SET sector = :s "
                        "WHERE symbol = :sym AND region = :region"
                    ), {"s": sector, "sym": sym, "region": region})
                updated += 1
            except Exception as e:
                log.warning("backfill_ipo_calendar_sectors(%s) failed: %s", sym, e)
        return {"ok": True, "checked": len(symbols), "updated": updated}
    except Exception as e:
        log.exception("backfill_ipo_calendar_sectors failed: %s", e)
        return {"ok": False, "error": str(e)}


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


# ---------------------------------------------------------------------------
# Structural market-cap resolution
# ---------------------------------------------------------------------------


def _implied_float(
    market_cap: float | None,
    offer_price: float | None,
    shares_offered: int | None,
) -> float | None:
    """Public float a given market_cap implies = shares_offered / total_shares.

    total_shares is back-solved as market_cap / offer_price. Returns the
    fraction of the company being floated, or None when inputs are insufficient
    to judge. A value above ~0.40 means the "market cap" is implausibly small
    relative to the offering — i.e. it is probably the offering size, not the
    company valuation.
    """
    if not market_cap or not offer_price or not shares_offered:
        return None
    if market_cap <= 0 or offer_price <= 0 or shares_offered <= 0:
        return None
    implied_total_shares = market_cap / offer_price
    if implied_total_shares <= 0:
        return None
    return shares_offered / implied_total_shares


def _market_cap_is_plausible(
    market_cap: float | None,
    offer_price: float | None,
    shares_offered: int | None,
) -> bool:
    """True if `market_cap` survives the float-plausibility guard.

    Permissive by design: when we cannot compute an implied float (missing
    offer_price or shares_offered) we do NOT reject — we only reject values we
    can prove are implausible.
    """
    flt = _implied_float(market_cap, offer_price, shares_offered)
    if flt is None:
        return True  # insufficient data to judge — don't block
    return flt <= _IPO_MAX_PLAUSIBLE_FLOAT


def _prospectus_market_cap_inputs(
    symbol: str, region: str
) -> tuple[float | None, int | None, int | None]:
    """(offer_price, total_post_offering_shares, shares_offered) from the
    extracted S-1, or (None, None, None).

    BOTH market-cap inputs are read from the prospectus — the FMP calendar
    routinely ships no offer price pre-pricing (SPCX is exactly this case), so
    gating the derivation on FMP's offer price would skip it entirely. Total
    shares prefers cap_table_summary.shares_outstanding_post_ipo, falling back
    to pre-IPO + offered. Gated by IPO_USE_PROSPECTUS_SHARES. Never raises.
    """
    if not _IPO_USE_PROSPECTUS_SHARES:
        return None, None, None
    try:
        from .ipo_prospectus_engine import get_latest_prospectus

        pros = get_latest_prospectus(symbol, region)
        if not pros:
            return None, None, None
        cap = pros.get("cap_table_summary") or {}
        if isinstance(cap, str):
            import json

            try:
                cap = json.loads(cap)
            except Exception:
                return None, None, None
        offer = _safe_float(cap.get("offer_price"))
        offered = _safe_int(cap.get("shares_offered"))
        total = _safe_int(cap.get("shares_outstanding_post_ipo"))
        if not (total and total > 0):
            pre = _safe_int(cap.get("shares_outstanding_pre_ipo"))
            total = (pre + offered) if (pre and offered) else None
        return offer, total, offered
    except Exception as e:
        log.warning("_prospectus_market_cap_inputs(%s) failed: %s", symbol, e)
        return None, None, None


def _resolve_ipo_market_cap(
    symbol: str,
    region: str,
    offer_price: float | None,
    shares_offered: int | None,
    fmp_market_cap: float | None,
) -> float | None:
    """Resolve an IPO's market cap with an ordered, guarded fallback chain.

    Order:
      1. DERIVED (authoritative): offer_price × total post-offering shares, BOTH
         read from the prospectus (the FMP calendar often ships no offer price
         pre-pricing, so we cannot rely on it). Guarded — a mis-extracted total
         would imply an impossible float and is rejected.
      2. Curated override (_MARKET_CAP_OVERRIDES) — we've manually verified FMP
         is wrong for this symbol, so it beats the unreliable FMP value. (FMP's
         SPCX payload reports the offering size, not the valuation, and ships
         no offer price, so the guard below cannot catch it on its own.)
      3. FMP marketCap — but only if it passes the float-plausibility guard.
      4. None — let the DB COALESCE keep any prior value.
    """
    if not _IPO_DERIVE_MARKET_CAP:
        # Legacy behavior: raw FMP value, with the override winning.
        return _MARKET_CAP_OVERRIDES.get(symbol, fmp_market_cap)

    # (1) Derived from the prospectus (authoritative): offer_price × total
    # post-offering shares, both from the S-1. Falls back to FMP's offer price
    # only if the prospectus lacks one. Guarded so a mis-extracted total cannot
    # reach the UI.
    p_offer, p_total, p_offered = _prospectus_market_cap_inputs(symbol, region)
    eff_offer = p_offer or offer_price
    eff_offered = p_offered or shares_offered
    if eff_offer and eff_offer > 0 and p_total and p_total > 0:
        derived = eff_offer * p_total
        if _market_cap_is_plausible(derived, eff_offer, eff_offered):
            log.info(
                "ipo_calendar: %s market_cap derived from prospectus "
                "(%.2f × %d = %.3e)", symbol, eff_offer, p_total, derived,
            )
            return derived
        log.warning(
            "ipo_calendar: rejected prospectus-derived market_cap %.3e for %s "
            "(offer=%.2f × total=%d implies %.1f%% float)",
            derived, symbol, eff_offer, p_total,
            (_implied_float(derived, eff_offer, eff_offered) or 0) * 100,
        )

    # (2) Curated override — manually verified, so it beats unreliable FMP.
    # Superseded by the prospectus-derived layer above once that is enabled.
    if symbol in _MARKET_CAP_OVERRIDES:
        log.info("ipo_calendar: %s using curated market-cap override %.3e",
                 symbol, _MARKET_CAP_OVERRIDES[symbol])
        return _MARKET_CAP_OVERRIDES[symbol]

    # (3) FMP marketCap, gated by the float-plausibility guard.
    if fmp_market_cap and fmp_market_cap > 0:
        if _market_cap_is_plausible(fmp_market_cap, offer_price, shares_offered):
            return fmp_market_cap
        flt = _implied_float(fmp_market_cap, offer_price, shares_offered)
        log.warning(
            "ipo_calendar: rejected FMP marketCap %.3e for %s — implies %.1f%% "
            "float (offer=%.2f, offered=%s); guard=%.0f%%",
            fmp_market_cap, symbol, (flt or 0) * 100, offer_price or 0,
            shares_offered, _IPO_MAX_PLAUSIBLE_FLOAT * 100,
        )

    # (4) Nothing trustworthy — None lets COALESCE keep the prior DB value.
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
    days_since = (today - dt).days
    if offer_price and days_since <= 1:
        return "priced"
    if days_since > _IPO_TRADING_GRADUATION_DAYS:
        # Hand off to the standard public-ticker pipeline (live price × SEC
        # shares outstanding). 'graduated' is intentionally NOT in the IPO
        # status set that analysis_eligibility._is_ipo_symbol routes on, so the
        # symbol falls through to the Lead Analyst from here, and the stale
        # market_cap_at_ipo estimate stops being the displayed value.
        return "graduated"
    if days_since > 1:
        return "trading"
    # The offering date has passed (dt <= today) but we couldn't promote it via
    # the 'priced' branch because FMP omitted the offer_price (e.g. SPCX). It has
    # still LISTED, so it must not stay 'upcoming' — that drops it from BOTH the
    # upcoming feed (future-gated: ipo_date >= today) AND the recent feed
    # (status-gated: priced/trading), i.e. it vanishes. Treat a just-listed
    # offering as 'priced'.
    return "priced"
