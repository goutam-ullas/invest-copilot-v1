#!/usr/bin/env python
"""Historical news backfill (Workstream A2 + A0).

Fetches per-symbol historical Polygon news into news_articles_raw for a set of
symbols, then optionally drains the classification queue so the chart's news
markers populate historical dates.

Usage (from services/api/, venv active):
    PYTHONPATH=. python scripts/backfill_news.py --active --years=2
    PYTHONPATH=. python scripts/backfill_news.py --symbols=AAPL,NVDA --years=2 --classify
    PYTHONPATH=. python scripts/backfill_news.py --drain-only        # A0: just flush backlog
"""
from __future__ import annotations

import argparse
import sys

from dotenv import load_dotenv

load_dotenv()


def _active_symbols(region: str) -> list[str]:
    try:
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        return list(get_all_active_coverage_symbols(region=region) or [])
    except Exception as e:
        print(f"  could not load active coverage: {e}")
        return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma-separated tickers")
    ap.add_argument("--active", action="store_true", help="use active-coverage symbols")
    ap.add_argument("--years", type=float, default=2.0)
    ap.add_argument("--region", default="us")
    ap.add_argument("--classify", action="store_true", help="drain classification after backfill")
    ap.add_argument("--drain-only", action="store_true", help="only flush the pending classification queue")
    ap.add_argument("--force", action="store_true", help="ignore the per-symbol freshness marker")
    args = ap.parse_args()

    from app.engines.news_backfill import ensure_symbol_news, drain_classification

    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    if args.drain_only:
        if syms:
            print(f"draining classification for {len(syms)} symbol(s) …")
            tot = 0
            for sym in syms:
                r = drain_classification(symbol=sym)
                c = r.get("classified", 0)
                tot += c
                print(f"  {sym}: classified={c}")
            print(f"  total classified: {tot}")
        else:
            print("draining classification backlog (global, newest-first) …")
            r = drain_classification()
            print(f"  classified: {r.get('classified')}")
        return 0

    if args.active:
        syms = list(dict.fromkeys(syms + _active_symbols(args.region)))
    if not syms:
        print("no symbols (pass --symbols=… or --active)")
        return 1

    print(f"backfilling {len(syms)} symbol(s) × {args.years}y …")
    tot_written = 0
    for i, sym in enumerate(syms, 1):
        r = ensure_symbol_news(sym, region=args.region, years=args.years,
                               classify=False, force=args.force)
        w = r.get("written", 0)
        tot_written += w
        print(f"  [{i}/{len(syms)}] {sym}: fetched={r.get('fetched')} written={w} {r.get('skipped','')}")

    print(f"total new articles: {tot_written}")
    if args.classify:
        print("draining classification …")
        r = drain_classification()
        print(f"  classified: {r.get('classified')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
