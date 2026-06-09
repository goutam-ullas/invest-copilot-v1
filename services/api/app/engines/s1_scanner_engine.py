"""S-1 Filing Scanner — auto-detect new IPO registrations from SEC EDGAR.

Scans EDGAR for recent S-1/S-1A filings and upserts them into ipo_calendar
with status='s1_filed'. This catches companies like SpaceX and Anthropic
the moment they file — before FMP picks them up and before a ticker is
even assigned.

Pipeline: EDGAR S-1 detected → ipo_calendar (s1_filed) → prospectus extraction → IPO analyst
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine

log = logging.getLogger(__name__)

IPO_ENGINE_ENABLED = settings.IPO_ENGINE_ENABLED
S1_SCAN_LOOKBACK_DAYS = int(getattr(settings, "S1_SCAN_LOOKBACK_DAYS", 30))


def scan_s1_filings(region: str = "us") -> dict[str, Any]:
    """Scan EDGAR for recent S-1/S-1A filings and upsert into ipo_calendar.

    Returns {"ok": bool, "discovered": int, "upserted": int}.
    """
    if not IPO_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "ipo_engine_disabled"}

    try:
        from ..integrations.sec_gov import search_recent_filings, fetch_recent_filings_us

        today = datetime.now(tz=timezone.utc)
        date_from = (today - timedelta(days=S1_SCAN_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
        date_to = today.strftime("%Y-%m-%d")

        filings = search_recent_filings(
            form_types=["S-1", "S-1/A"],
            date_from=date_from,
            date_to=date_to,
            max_results=100,
        )

        if not filings:
            filings = _fallback_scan_known_universe(date_from)

        eng = get_engine()
        upserted = 0
        with eng.connect() as conn:
            for f in filings:
                entity_name = (f.get("entity_name") or "").strip()
                cik = f.get("cik", "")
                ticker = f.get("ticker")
                filed_at = f.get("filed_at", "")

                if not entity_name and not ticker:
                    continue

                symbol = ticker or f"CIK-{cik.lstrip('0')}"

                _upsert_s1_filing(
                    conn, symbol, entity_name, cik, filed_at, region
                )
                upserted += 1

            conn.commit()

        log.info("s1_scanner: discovered %d S-1 filings, upserted %d", len(filings), upserted)
        return {"ok": True, "discovered": len(filings), "upserted": upserted}

    except Exception as e:
        log.exception("s1_scanner failed: %s", e)
        return {"ok": False, "error": str(e)}


def _fallback_scan_known_universe(date_from: str) -> list[dict]:
    """When EFTS is unavailable, scan ipo_calendar symbols + ipo_watchlist
    entries for S-1 filings via the per-CIK submissions API."""
    from ..integrations.sec_gov import fetch_recent_filings_us, ticker_to_cik, cik_to_ticker

    candidates: list[str] = []

    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM ipo_calendar
                WHERE status IN ('upcoming', 's1_filed')
                  AND region = 'us'
            """)).fetchall()
            candidates.extend(r[0] for r in rows)

            try:
                wl_rows = conn.execute(text("""
                    SELECT DISTINCT symbol FROM ipo_watchlist
                    WHERE symbol IS NOT NULL AND symbol != ''
                """)).fetchall()
                candidates.extend(r[0] for r in wl_rows)
            except Exception:
                pass
    except Exception:
        pass

    results = []
    for sym in set(candidates):
        if sym.startswith("CIK-"):
            continue
        try:
            filings = fetch_recent_filings_us(sym, form_types=["S-1", "S-1/A"], max_n=1)
            for f in filings:
                if f.get("filedAt", "") >= date_from:
                    cik = ticker_to_cik(sym)
                    results.append({
                        "entity_name": "",
                        "cik": cik or "",
                        "ticker": sym,
                        "form_type": f.get("formType", "S-1"),
                        "filed_at": f.get("filedAt", ""),
                    })
        except Exception:
            continue

    return results


def _upsert_s1_filing(
    conn, symbol: str, company_name: str, cik: str, filed_at: str, region: str
) -> None:
    """Upsert an S-1 filing into ipo_calendar with status='s1_filed'."""
    now = datetime.now(tz=timezone.utc).isoformat()

    if conn.engine.dialect.name == "sqlite":
        conn.execute(text("""
            INSERT INTO ipo_calendar (
                symbol, company_name, region, status, source, fetched_at
            ) VALUES (
                :sym, :name, :region, 's1_filed', 'sec_edgar', :now
            )
            ON CONFLICT(symbol, region) DO UPDATE SET
                company_name = COALESCE(
                    CASE WHEN ipo_calendar.company_name IS NULL OR ipo_calendar.company_name = ''
                         THEN excluded.company_name
                         ELSE ipo_calendar.company_name
                    END,
                    excluded.company_name
                ),
                status = CASE
                    WHEN ipo_calendar.status IN ('upcoming', 'priced', 'trading')
                    THEN ipo_calendar.status
                    ELSE 's1_filed'
                END,
                fetched_at = excluded.fetched_at
        """), {"sym": symbol, "name": company_name, "region": region, "now": now})
    else:
        conn.execute(text("""
            INSERT INTO ipo_calendar (
                symbol, company_name, region, status, source, fetched_at
            ) VALUES (
                :sym, :name, :region, 's1_filed', 'sec_edgar', :now
            )
            ON CONFLICT (symbol, region) DO UPDATE SET
                company_name = COALESCE(
                    CASE WHEN ipo_calendar.company_name IS NULL OR ipo_calendar.company_name = ''
                         THEN EXCLUDED.company_name
                         ELSE ipo_calendar.company_name
                    END,
                    EXCLUDED.company_name
                ),
                status = CASE
                    WHEN ipo_calendar.status IN ('upcoming', 'priced', 'trading')
                    THEN ipo_calendar.status
                    ELSE 's1_filed'
                END,
                fetched_at = EXCLUDED.fetched_at
        """), {"sym": symbol, "name": company_name, "region": region, "now": now})


def get_s1_filed_ipos(region: str = "us") -> list[dict[str, Any]]:
    """Return IPOs with status='s1_filed' — filed but not yet on FMP calendar."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT * FROM ipo_calendar
                WHERE region = :region
                  AND status = 's1_filed'
                ORDER BY fetched_at DESC
            """), {"region": region}).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("get_s1_filed_ipos failed: %s", e)
        return []
