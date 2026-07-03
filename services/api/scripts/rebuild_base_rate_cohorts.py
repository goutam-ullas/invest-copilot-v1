#!/usr/bin/env python3
"""Recompute the base-rate library from the deep, clean company_facts.

Expectations Engine PR-1.2. Heavy (walks every symbol's full annual FY series
+ builds forward-outcome distributions), so it runs as a script / nightly job
rather than inline. Idempotent — cohort cells are upserted on their unique key.

Run ONCE on Fly to populate cohorts, then verify sane distributions
(mega-cap 10y rev-CAGR median low single digits; margin r ≈ 0.7–0.9).

Usage:
  Local:  XE_BASE_RATES_ENABLED=1 PYTHONPATH=. \
            python scripts/rebuild_base_rate_cohorts.py [--max-symbols N] \
                   [--horizons 1,3,5,10] [--region us] [--verify]
  Fly:    fly ssh console -a api-morning-silence-6501 \
            -C "sh -c 'cd /app/services/api && XE_BASE_RATES_ENABLED=1 \
                 python -m scripts.rebuild_base_rate_cohorts --verify'"

NOTE (deploy discipline): `fly secrets set` restarts machines and kills
detached jobs, so set XE_BASE_RATES_ENABLED BEFORE launching a long run, or
pass it inline as above (the script also self-sets it — explicit invocation IS
the consent).
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, ".")

# The recompute is flag-gated; the explicit invocation IS the consent.
os.environ.setdefault("XE_BASE_RATES_ENABLED", "1")

from app.engines.expectations import base_rate_engine as bre  # noqa: E402


def _verify() -> None:
    """Print a few sane-distribution spot checks after a rebuild."""
    from app.db import get_engine
    from sqlalchemy import text
    eng = get_engine()
    with eng.connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM base_rate_cohorts")).scalar()
        by_metric = conn.execute(text(
            "SELECT metric, source, COUNT(*), AVG(n) FROM base_rate_cohorts "
            "GROUP BY metric, source ORDER BY metric, source"
        )).fetchall()
        print(f"\n=== base_rate_cohorts: {total} rows ===")
        for m, src, c, avn in by_metric:
            print(f"  {m:16s} {src:11s} cells={c:5d} avg_n={avn}")
        print("\n=== sanity spot-checks ===")
        # global margin_delta persistence r across horizons (expect ~0.7–0.9 @1y)
        for h in (1, 3, 5, 10):
            row = conn.execute(text(
                "SELECT r_direct, n FROM base_rate_cohorts WHERE cohort_key='ALL' "
                "AND metric='margin_delta' AND horizon_yrs=:h AND source='xbrl'"
            ), {"h": h}).fetchone()
            if row:
                print(f"  margin level-persistence r @{h}y = "
                      f"{row[0]:.3f} (n={row[1]})" if row[0] is not None
                      else f"  margin r @{h}y = None (n={row[1]})")
        # global rev_cagr persistence (expect near-zero — growth doesn't persist)
        for h in (1, 3, 5):
            row = conn.execute(text(
                "SELECT r_direct, mean, n FROM base_rate_cohorts WHERE cohort_key='ALL' "
                "AND metric='rev_cagr' AND horizon_yrs=:h AND source='xbrl'"
            ), {"h": h}).fetchone()
            if row:
                r = f"{row[0]:.3f}" if row[0] is not None else "None"
                mn = f"{row[1]:.3f}" if row[1] is not None else "None"
                print(f"  rev_cagr growth-persistence r @{h}y = {r}, mean = {mn} (n={row[2]})")
        # largest size-decile 10y rev CAGR median (expect low single digits)
        row = conn.execute(text(
            "SELECT cohort_key, median, n FROM base_rate_cohorts "
            "WHERE metric='rev_cagr' AND horizon_yrs=10 AND cohort_level='size' "
            "AND source='xbrl' ORDER BY cohort_key DESC LIMIT 3"
        )).fetchall()
        for ck, med, n in row:
            med_s = f"{med*100:.1f}%" if med is not None else "None"
            print(f"  10y rev CAGR median [{ck}] = {med_s} (n={n})")


def main() -> int:
    ap = argparse.ArgumentParser(description="Rebuild the base-rate cohort library")
    ap.add_argument("--region", default="us")
    ap.add_argument("--max-symbols", type=int, default=None,
                    help="cap universe size (default: all symbols with FY facts)")
    ap.add_argument("--horizons", default="1,3,5,10",
                    help="comma-separated forward horizons in years")
    ap.add_argument("--verify", action="store_true",
                    help="print sane-distribution spot checks after the rebuild")
    args = ap.parse_args()

    horizons = tuple(int(x) for x in args.horizons.split(",") if x.strip().isdigit())
    result = bre.rebuild_base_rate_cohorts(
        symbols=None, horizons=horizons, region=args.region,
        max_symbols=args.max_symbols,
    )
    print(result)
    if args.verify and result.get("ok"):
        _verify()
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
