#!/usr/bin/env python3
"""
Phase 7.33 — universe-wide stock-splits backfill.

Walks distinct tickers in `portfolio_positions`, `portfolio_lots`, and
`coverage_universe`, calls `splits_engine.fetch_and_persist_splits` for
each, and prints a summary. Safe to re-run (UPSERT via PK). Budgeting:
~200 symbols × ~0.5s throttle = ~100s on a warm cache; FMP Starter
limit is 750/min, so nowhere near it.

Run `seed_splits_hardcoded.py` first so the big-cap splits are
present even if FMP is degraded.

Usage:
    python -m scripts.backfill_splits [--limit N] [--symbols NVDA,AAPL,...]
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=None,
                        help="Cap how many symbols to process.")
    parser.add_argument("--symbols", type=str, default=None,
                        help="Comma-separated override list (skips universe scan).")
    args = parser.parse_args()

    sys.path.insert(0, "/app")
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from app.engines.splits_engine import run_splits_refresh

    symbols: list[str] | None
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = None

    results = run_splits_refresh(symbols)

    if args.limit and symbols is None:
        results = dict(list(results.items())[: args.limit])

    wrote_any = {k: v for k, v in results.items() if v > 0}
    log.info("backfill complete: %d symbols scanned, %d returned split history",
             len(results), len(wrote_any))
    for sym, n in sorted(wrote_any.items(), key=lambda kv: -kv[1])[:20]:
        log.info("  %s: %d splits", sym, n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
