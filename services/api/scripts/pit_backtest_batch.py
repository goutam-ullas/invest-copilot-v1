#!/usr/bin/env python3
"""Phase 7.14b — CLI runner for PIT backtest anchor grid.

Usage:
    python -m scripts.pit_backtest_batch                    # full grid, default universe
    python -m scripts.pit_backtest_batch --dry-run          # show plan, no writes
    python -m scripts.pit_backtest_batch --symbols AAPL MSFT --anchors 2025-10-01

Default grid (per audit in Phase 7.14 plan):
    [2024-10-01, 2025-01-01, 2025-04-01, 2025-07-01, 2025-10-01, 2026-02-01]

Default universe:
    Symbols that appear in both `analyst_rankings` AND `comps_analysis`
    (known-actively-tracked ~70 symbols). Override via --symbols.

Idempotent: reruns update existing rows via composite PK. Safe to re-invoke.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow running as `python scripts/pit_backtest_batch.py` from services/api
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text  # noqa: E402


_DEFAULT_ANCHORS = [
    "2024-10-01",
    "2025-01-01",
    "2025-04-01",
    "2025-07-01",
    "2025-10-01",
    "2026-02-01",
]


def _default_universe(eng) -> list[str]:
    """~70 actively-tracked symbols: must appear in analyst_rankings + comps_analysis."""
    with eng.connect() as conn:
        try:
            rows = conn.execute(text("""
                SELECT DISTINCT ar.symbol
                FROM analyst_rankings ar
                JOIN comps_analysis ca ON ca.symbol = ar.symbol
                ORDER BY ar.symbol
            """)).fetchall()
            syms = [str(r[0]) for r in rows]
            if syms:
                return syms
        except Exception:
            pass
        # Fallback: just analyst_rankings
        try:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM analyst_rankings ORDER BY symbol LIMIT 200"
            )).fetchall()
            return [str(r[0]) for r in rows]
        except Exception:
            return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", nargs="+", default=_DEFAULT_ANCHORS,
                    help="YYYY-MM-DD anchor dates (default: 6-date grid)")
    ap.add_argument("--symbols", nargs="+", default=None,
                    help="Symbols to run (default: actively-tracked universe)")
    ap.add_argument("--region", default="us")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print plan without writing")
    args = ap.parse_args()

    from app.db import get_engine
    from app.evals.pit_backtest import run_anchor

    eng = get_engine()

    symbols = args.symbols or _default_universe(eng)
    if not symbols:
        print("No symbols to run. Specify --symbols or seed analyst_rankings.")
        return 1

    print(f"\n=== PIT backtest batch ===")
    print(f"Anchors  : {', '.join(args.anchors)}")
    print(f"Symbols  : {len(symbols)} — {', '.join(symbols[:5])}{'...' if len(symbols) > 5 else ''}")
    print(f"Region   : {args.region}")
    print(f"Dry run  : {args.dry_run}")
    print()

    if args.dry_run:
        total = len(args.anchors) * len(symbols)
        # 5 methods: dcf, peer, forward_pe, peer_multiples, consensus_pt
        print(f"Would attempt {total} (anchor × symbol) computations, writing ≤{total * 5} rows "
              f"(dcf, peer, forward_pe, peer_multiples, consensus_pt).")
        return 0

    totals: dict[str, int] = {}
    batch_start = time.time()

    for anchor in args.anchors:
        t0 = time.time()
        stats = run_anchor(anchor_date=anchor, symbols=symbols, region=args.region)
        elapsed = time.time() - t0
        print(f"  {anchor}: attempted={stats.get('attempted',0)}  "
              f"dcf={stats.get('dcf_written',0)}  peer={stats.get('peer_written',0)}  "
              f"fwd_pe={stats.get('forward_pe_written',0)}  "
              f"peer_mult={stats.get('peer_multiples_written',0)}  "
              f"cons_pt={stats.get('consensus_pt_written',0)}  "
              f"no_px={stats.get('no_entry_price',0)}  ({elapsed:.1f}s)")
        for k, v in stats.items():
            totals[k] = totals.get(k, 0) + v

    print()
    print(f"=== Total  ({time.time() - batch_start:.1f}s) ===")
    for k, v in sorted(totals.items()):
        print(f"  {k}: {v}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
