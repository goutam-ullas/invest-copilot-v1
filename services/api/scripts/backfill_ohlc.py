#!/usr/bin/env python3
"""Backfill open/high/low on existing market_price_daily rows.

Migration v20260616_0183 added the OHLC columns and the polygon ingest writes
them going forward, but the ~2.3M pre-existing rows have NULL high/low — so the
OHLC-dependent technicals (stochastic, pivot, volume-climax) stay inert until a
re-ingest. This script forces a fresh polygon fetch per symbol
(`sync_daily_history(..., force_refresh=True)`), whose `_upsert_history_rows`
COALESCEs open/high/low onto the existing rows.

Runs in the PROD environment (needs the polygon key + DB on Fly):

    fly ssh console -a api-morning-silence-6501 \
      -C "python services/api/scripts/backfill_ohlc.py --limit 50 --dry-run"

Scope (default): the covered universe (hot + warm tiers) plus the 11 GICS
sector ETFs — the symbols whose deep-dive renders the technicals and the ETFs
fund_flow needs. Use --all to sweep every us symbol still missing OHLC.

Idempotent: re-running only re-fills NULLs (polygon rows carry OHLC; the upsert
COALESCEs). stooq/FMP-sourced symbols have no OHLC upstream and stay NULL.
"""
from __future__ import annotations

import argparse
import sys
import time

from sqlalchemy import text

sys.path.insert(0, ".")

from app.db import get_engine
from app.data.market_data import sync_daily_history
from app.engines.fund_flow_engine import SECTOR_ETFS


def _ohlc_coverage(region: str) -> tuple[int, int]:
    """Return (rows_with_high, total_rows) for the region."""
    with get_engine().connect() as c:
        row = c.execute(text(
            "SELECT COUNT(high), COUNT(*) FROM market_price_daily WHERE region = :r"
        ), {"r": region}).fetchone()
    return int(row[0] or 0), int(row[1] or 0)


def _symbols_missing_ohlc(region: str) -> list[str]:
    with get_engine().connect() as c:
        rows = c.execute(text(
            "SELECT DISTINCT symbol FROM market_price_daily "
            "WHERE region = :r AND high IS NULL ORDER BY symbol"
        ), {"r": region}).fetchall()
    return [r[0] for r in rows if r[0]]


def _covered_universe(region: str) -> list[str]:
    """Hot + warm tiers + the 11 sector ETFs, de-duped, order-stable."""
    from app.engines.symbol_priority import get_hot_symbols, get_warm_symbols
    seen: dict[str, None] = {}
    for getter in (get_hot_symbols, get_warm_symbols):
        try:
            for s in getter(region=region):
                if s:
                    seen.setdefault(s.strip().upper(), None)
        except Exception as e:
            print(f"  warn: {getter.__name__} failed: {e}")
    for etf in SECTOR_ETFS.values():
        seen.setdefault(etf.upper(), None)
    return list(seen.keys())


def main() -> int:
    ap = argparse.ArgumentParser(description="Backfill OHLC on market_price_daily")
    ap.add_argument("--symbols", help="comma-separated explicit symbols")
    ap.add_argument("--all", action="store_true",
                    help="every us symbol still missing OHLC (large)")
    ap.add_argument("--screener", action="store_true",
                    help="the user_screener_rankings universe (what users browse)")
    ap.add_argument("--region", default="us")
    ap.add_argument("--lookback-days", type=int, default=400)
    ap.add_argument("--limit", type=int, default=0, help="cap symbols processed (0 = no cap)")
    ap.add_argument("--sleep", type=float, default=0.0, help="seconds between symbols (throttle)")
    ap.add_argument("--dry-run", action="store_true", help="list the symbols, fetch nothing")
    args = ap.parse_args()
    region = args.region

    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    elif args.all:
        symbols = _symbols_missing_ohlc(region)
    elif args.screener:
        with get_engine().connect() as c:
            rows = c.execute(text(
                "SELECT DISTINCT symbol FROM user_screener_rankings ORDER BY symbol"
            )).fetchall()
        symbols = [r[0] for r in rows if r[0]]
    else:
        symbols = _covered_universe(region)

    if args.limit and args.limit > 0:
        symbols = symbols[: args.limit]

    with_high, total = _ohlc_coverage(region)
    print(f"OHLC coverage before: {with_high:,}/{total:,} rows "
          f"({(with_high / total * 100 if total else 0):.2f}%)")
    print(f"Backfilling {len(symbols)} symbols (lookback={args.lookback_days}d, "
          f"region={region}){' [DRY RUN]' if args.dry_run else ''}")

    if args.dry_run:
        print("  " + ", ".join(symbols[:60]) + (" ..." if len(symbols) > 60 else ""))
        return 0

    ok = err = no_data = 0
    for i, sym in enumerate(symbols, 1):
        try:
            res = sync_daily_history(
                sym, lookback_days=args.lookback_days, region=region, force_refresh=True
            )
            if res.get("ok") and not res.get("from_store"):
                ok += 1
                src = res.get("source")
                if src not in ("polygon",):
                    # non-polygon providers carry no OHLC — flag it
                    no_data += 1
            elif res.get("ok"):
                no_data += 1  # served from store, nothing fetched
            else:
                err += 1
        except Exception as e:
            err += 1
            print(f"  {sym}: ERROR {str(e)[:80]}")
        if i % 25 == 0 or i == len(symbols):
            print(f"  [{i}/{len(symbols)}] fetched={ok} no_ohlc_source={no_data} errors={err}")
        if args.sleep > 0:
            time.sleep(args.sleep)

    with_high2, total2 = _ohlc_coverage(region)
    print(f"OHLC coverage after:  {with_high2:,}/{total2:,} rows "
          f"({(with_high2 / total2 * 100 if total2 else 0):.2f}%)  "
          f"(+{with_high2 - with_high:,})")
    print(f"Done: {ok} fetched, {no_data} no-OHLC-source/from-store, {err} errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
