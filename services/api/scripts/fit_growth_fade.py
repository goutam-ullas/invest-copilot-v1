#!/usr/bin/env python3
"""Fit the growth fade base rate from the facts table and store it (register 74).
    python -m scripts.fit_growth_fade [--dry-run]
Deterministic, no model call. Pre-registered bins on the starting rate:
below 0%, 0-10%, 10-25%, 25-40%, 40% and above. Prints the table and the
sample sizes; every read then carries the fitted half-life in its trend basis.
"""
from __future__ import annotations
import json
import sys


def main() -> int:
    dry = "--dry-run" in sys.argv[1:]
    from app.db import get_engine
    from app.engines.drivers import fade as F
    with get_engine().connect() as conn:
        fit = F.fit_priors(conn)
        print(f"panel: {fit['company_years']:,} company-years from {fit['names']} names; panel median growth {fit['long_run']:+.1%}")
        for b in fit["bins"]:
            print(f"  start {b['name']:14s} n={b['n']:6,}  half-life={b['half_life']}  medians={b.get('medians')}  n_by_year={b.get('n_by_year')}")
        if dry:
            print("DRY RUN: nothing stored"); return 0
        n = F.persist_priors(conn, fit)
        print(f"stored {n} bins")
        print(json.dumps({k: v for k, v in fit.items() if k != 'bins'}, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
