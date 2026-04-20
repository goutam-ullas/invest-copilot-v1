#!/usr/bin/env python3
"""Phase 7.15a — reconcile `data_freshness` ghost rows.

Usage:
    python -m scripts.reconcile_data_freshness --dry-run        # preview only
    python -m scripts.reconcile_data_freshness --execute        # delete ghosts
    python -m scripts.reconcile_data_freshness --age-days 21    # custom threshold

Deletes rows from `data_freshness` where:
  1. `last_refreshed < now - age_days` (default 14), AND
  2. The symbol is NOT in the active universe (screen_results recent,
     portfolio_positions held, or coverage_universe tiered).

Idempotent. Safe to re-run. See engines/data_freshness_cleanup.py for the
definition of "active universe".
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="Print what would be deleted without committing")
    ap.add_argument("--execute", action="store_true",
                    help="Actually delete ghost rows (required for writes)")
    ap.add_argument("--age-days", type=int, default=14,
                    help="Rows older than this + not in active universe (default 14)")
    args = ap.parse_args()

    if not args.dry_run and not args.execute:
        print("Specify either --dry-run (safe preview) or --execute (writes).")
        return 1
    if args.dry_run and args.execute:
        print("Pick one: --dry-run OR --execute, not both.")
        return 1

    from app.db import get_engine
    from app.engines.data_freshness_cleanup import cleanup_ghost_rows

    eng = get_engine()
    dry = args.dry_run
    print(f"\n=== data_freshness reconciliation ({'DRY RUN' if dry else 'EXECUTE'}) ===")
    print(f"Age threshold: {args.age_days} days")
    print()

    with eng.connect() as conn:
        result = cleanup_ghost_rows(conn, age_days=args.age_days, dry_run=dry)

    print(f"Active universe: {result['active_universe_size']} symbols")
    print(f"Total rows before: {result['total_before']}")
    print(f"Ghosts identified: {result['ghosts_identified']}")
    print()

    print(f"{'Source':30s} {'Before':>8s} {'Ghost':>8s} {'Keep':>8s}")
    print("-" * 60)
    for src in sorted(result["per_source_before"].keys()):
        b = result["per_source_before"].get(src, 0)
        g = result["per_source_ghosts"].get(src, 0)
        k = b - g
        print(f"{src:30s} {b:>8d} {g:>8d} {k:>8d}")

    print()
    if dry:
        print(f"DRY RUN — no rows deleted. Re-run with --execute to apply.")
    else:
        print(f"Deleted {result['deleted']} ghost rows.")
        print(f"Total rows after: {result['total_after']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
