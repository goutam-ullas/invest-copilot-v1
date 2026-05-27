"""
Short-interest read helpers.

Reads the bi-monthly FINRA consolidated short-interest data ingested into the
`finra_short_interest` table by `phase1_sources.py` and shapes it into a compact
signal for the Lead Analyst briefing.

FINRA gives outstanding short interest (shares), prior-period short interest,
average daily volume, and days-to-cover directly. "% of float" requires a shares
figure, derived opportunistically from `company_facts` (graceful — omitted when
unavailable). Never raises; returns None when no data.
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

SHORT_INTEREST_SIGNAL_ENABLED = os.getenv("SHORT_INTEREST_SIGNAL_ENABLED", "1").lower() in ("1", "true", "yes")


def _to_float(v: object) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _iso_date(v: object) -> str | None:
    if v is None:
        return None
    s = str(v)
    # TIMESTAMPTZ in Postgres → "2026-04-30 00:00:00+00"; TEXT in SQLite varies.
    return s[:10] if len(s) >= 10 else s


def _fetch_shares_outstanding(conn, symbol: str) -> float | None:
    """Latest reported shares outstanding from company_facts (best-effort)."""
    try:
        row = conn.execute(
            text(
                """
                SELECT value FROM company_facts
                WHERE symbol = :s
                  AND concept IN ('CommonStockSharesOutstanding',
                                  'EntityCommonStockSharesOutstanding',
                                  'WeightedAverageNumberOfSharesOutstandingBasic')
                  AND value IS NOT NULL
                ORDER BY period_end DESC
                LIMIT 1
                """
            ),
            {"s": symbol},
        ).fetchone()
        val = _to_float(row[0]) if row else None
        return val if val and val > 0 else None
    except Exception as e:  # noqa: BLE001
        log.debug("short_interest shares lookup failed for %s: %s", symbol, e)
        return None


def fetch_short_interest_signal(symbol: str, *, region: str = "us") -> dict | None:
    """
    Latest FINRA consolidated short-interest signal for a symbol.

    Returns a dict with shares short, days-to-cover, change vs prior settlement,
    and (when shares outstanding is derivable) short interest as % of shares
    outstanding — or None when no row exists. Never raises.
    """
    if not SHORT_INTEREST_SIGNAL_ENABLED:
        return None
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT settlement_date, current_short_interest, previous_short_interest,
                           average_daily_volume, days_to_cover
                    FROM finra_short_interest
                    WHERE symbol = :s AND region = :r
                    ORDER BY settlement_date DESC
                    LIMIT 1
                    """
                ),
                {"s": sym, "r": (region or "us").lower()},
            ).fetchone()
            if not row:
                return None
            m = row._mapping
            current = _to_float(m.get("current_short_interest"))
            previous = _to_float(m.get("previous_short_interest"))
            adv = _to_float(m.get("average_daily_volume"))
            days_to_cover = _to_float(m.get("days_to_cover"))
            if days_to_cover is None and current and adv and adv > 0:
                days_to_cover = current / adv

            change_shares = None
            change_pct = None
            if current is not None and previous is not None:
                change_shares = current - previous
                if previous > 0:
                    change_pct = round((current - previous) / previous * 100.0, 1)

            shares_out = _fetch_shares_outstanding(conn, sym)
            pct_of_shares = None
            if current and shares_out:
                pct_of_shares = round(current / shares_out * 100.0, 2)

        if current is None:
            return None
        return {
            "settlement_date": _iso_date(m.get("settlement_date")),
            "short_interest_shares": current,
            "previous_short_interest_shares": previous,
            "change_shares": change_shares,
            "change_pct": change_pct,
            "days_to_cover": round(days_to_cover, 2) if days_to_cover is not None else None,
            "average_daily_volume": adv,
            "pct_of_shares_outstanding": pct_of_shares,
            "source": "finra:consolidatedShortInterest",
        }
    except Exception as e:  # noqa: BLE001
        log.warning("fetch_short_interest_signal(%s) failed: %s", sym, e)
        return None
