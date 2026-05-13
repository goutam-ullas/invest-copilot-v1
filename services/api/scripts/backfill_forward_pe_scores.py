#!/usr/bin/env python3
"""Phase Q8d (2026-05-13) — one-shot backfill of the Forward-PE
accuracy backtest table.

Usage:
    PYTHONPATH=. python scripts/backfill_forward_pe_scores.py \
        --days-back 180 \
        --limit 500 \
        --skip-judge        # quantitative-only, no Haiku cost
        --region us

By default this runs Haiku judge on every scored row (~$0.001 each).
Pass --skip-judge for a free quant-only backfill; the daily cron will
fill in judge scores for new rows going forward.

Idempotent — re-running skips (symbol, la_run_ts, scenario, window)
tuples that already have a row in `forward_pe_backtest_runs`.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
logging.getLogger("app.engines.forward_pe_backtest").setLevel(logging.INFO)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days-back", type=int, default=180,
                        help="Score every LA row in the last N days. Default 180.")
    parser.add_argument("--limit", type=int, default=500,
                        help="Hard cap on rows scored. Default 500.")
    parser.add_argument("--skip-judge", action="store_true",
                        help="Skip Haiku judge call — quant-only, free.")
    parser.add_argument("--region", default="us",
                        help="Region (default us).")
    args = parser.parse_args()

    from app.engines.forward_pe_backtest import run_backfill

    print(
        f"Backfilling forward_pe_backtest_runs: "
        f"days_back={args.days_back} limit={args.limit} "
        f"skip_judge={args.skip_judge} region={args.region}",
        flush=True,
    )
    result = run_backfill(
        region=args.region,
        days_back=args.days_back,
        limit=args.limit,
        skip_judge=args.skip_judge,
    )
    print("\nResult:")
    print(json.dumps(result, indent=2, default=str))

    if not result.get("ok"):
        sys.exit(1)
    print(
        f"\nDone. {result.get('rows_scored', 0)} rows scored, "
        f"{result.get('rows_skipped', 0)} skipped, "
        f"{result.get('rows_failed', 0)} failed."
    )


if __name__ == "__main__":
    main()
