"""One-time (rerunnable) backfill: populate analyst_research.industry.

Resolves each unique symbol's GICS industry-group via:
  1. FMP /profile (preferred; already integrated)
  2. Finnhub /company-profile2 (fallback)
  3. symbol_enrichment.industry (local fallback)
  4. screen_results.industry (local fallback)

Per-symbol failures are logged and the run continues. Rerunnable —
only updates rows still NULL.

Usage:
    cd services/api
    PYTHONPATH=. .venv312/bin/python scripts/backfill_analyst_research_industry.py [--limit N] [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from typing import Any

import requests
from sqlalchemy import text

from app.db import get_engine

log = logging.getLogger(__name__)


FMP_API_KEY = os.getenv("FMP_API_KEY", "")
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")


def _fetch_industry_via_fmp(symbol: str, *, timeout: float = 10.0) -> str | None:
    if not FMP_API_KEY:
        return None
    try:
        url = f"https://financialmodelingprep.com/api/v3/profile/{symbol}"
        resp = requests.get(url, params={"apikey": FMP_API_KEY}, timeout=timeout)
        if resp.status_code != 200:
            return None
        data = resp.json() or []
        if not data:
            return None
        ind = (data[0] or {}).get("industry")
        if ind and isinstance(ind, str) and ind.strip():
            return ind.strip()
    except Exception as e:
        log.debug("backfill fmp %s: %s", symbol, e)
    return None


def _fetch_industry_via_finnhub(symbol: str, *, timeout: float = 10.0) -> str | None:
    if not FINNHUB_API_KEY:
        return None
    try:
        url = "https://finnhub.io/api/v1/stock/profile2"
        resp = requests.get(
            url,
            params={"symbol": symbol, "token": FINNHUB_API_KEY},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        data = resp.json() or {}
        ind = data.get("finnhubIndustry")
        if ind and isinstance(ind, str) and ind.strip():
            return ind.strip()
    except Exception as e:
        log.debug("backfill finnhub %s: %s", symbol, e)
    return None


def _fetch_industry_via_local(symbol: str, conn) -> str | None:
    for sql in (
        "SELECT industry FROM symbol_enrichment WHERE symbol = :sym AND industry IS NOT NULL LIMIT 1",
        "SELECT industry FROM screen_results WHERE symbol = :sym AND industry IS NOT NULL ORDER BY run_ts DESC LIMIT 1",
    ):
        try:
            row = conn.execute(text(sql), {"sym": symbol}).fetchone()
            if row and row[0] and isinstance(row[0], str) and row[0].strip():
                return row[0].strip()
        except Exception as e:
            log.debug("backfill local %s: %s", symbol, e)
    return None


def _fetch_industry_for_symbol(symbol: str, *, conn) -> str | None:
    return (
        _fetch_industry_via_fmp(symbol)
        or _fetch_industry_via_finnhub(symbol)
        or _fetch_industry_via_local(symbol, conn)
    )


def main(limit: int | None = None, *, dry_run: bool = False) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT symbol
            FROM analyst_research
            WHERE industry IS NULL
        """)).fetchall()

    symbols = [r[0] for r in rows if r and r[0]]
    if limit:
        symbols = symbols[:limit]
    log.info("backfill: %d symbols missing industry", len(symbols))

    ok = 0
    fail = 0
    for sym in symbols:
        try:
            with eng.connect() as conn:
                industry = _fetch_industry_for_symbol(sym, conn=conn)
            if not industry:
                fail += 1
                continue
            if dry_run:
                log.info("DRY-RUN %s -> %s", sym, industry)
                ok += 1
                continue
            with eng.connect() as conn:
                conn.execute(
                    text(
                        "UPDATE analyst_research SET industry = :ind "
                        "WHERE symbol = :sym AND industry IS NULL"
                    ),
                    {"ind": industry, "sym": sym},
                )
                conn.commit()
            ok += 1
            log.info("%s -> %s", sym, industry)
        except Exception as e:
            log.warning("backfill %s failed: %s", sym, e)
            fail += 1
        time.sleep(0.25)

    log.info("backfill done: ok=%d fail=%d total=%d", ok, fail, len(symbols))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    raise SystemExit(main(limit=args.limit, dry_run=args.dry_run))
