#!/usr/bin/env python3
"""One-off: map all persisted lead_analyst:v1 verdicts into forecast_ledger.

Expectations Engine PR-0.3. Idempotent — safe to re-run; the ledger's unique
key skips rows already written. The nightly scheduler job keeps sweeping new
LA runs afterwards (job_forecast_resolution → run_incumbent_sweep).

Usage:
  Local:  XE_INCUMBENT_LEDGER_ENABLED=1 PYTHONPATH=. \
            python scripts/backfill_incumbent_ledger.py [--limit N] [--region us]
  Fly:    fly ssh console -a api-morning-silence-6501 \
            -C "sh -c 'cd /app && XE_INCUMBENT_LEDGER_ENABLED=1 python services/api/scripts/backfill_incumbent_ledger.py'"
          (adjust the path to wherever the app lives in the image; use
           `python -m scripts.backfill_incumbent_ledger` from services/api)
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, ".")

# The engine is flag-gated; the explicit invocation IS the consent.
os.environ.setdefault("XE_INCUMBENT_LEDGER_ENABLED", "1")

from app.engines.expectations.incumbent_adapter import run_incumbent_backfill  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Backfill LA verdicts into forecast_ledger")
    ap.add_argument("--region", default="us")
    ap.add_argument("--limit", type=int, default=None,
                    help="cap analyst_research rows scanned (default: all)")
    args = ap.parse_args()

    result = run_incumbent_backfill(region=args.region, limit=args.limit)
    print(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
