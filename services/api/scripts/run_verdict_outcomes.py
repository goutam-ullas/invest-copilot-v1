#!/usr/bin/env python3
"""Backfill realized-return outcomes for all Lead Analyst verdicts, then print
the matured by-view × horizon summary.

Usage:  python scripts/run_verdict_outcomes.py
"""
from __future__ import annotations

from app.engines.verdict_outcomes import run_verdict_outcomes_backfill, summarize_outcomes


def main() -> int:
    res = run_verdict_outcomes_backfill()
    print("backfill:", res)
    summ = summarize_outcomes()
    print("\n=== matured outcomes (view x horizon) ===")
    rows = summ.get("rows") or []
    if not rows:
        print("  (no matured rows yet — verdicts too young; rerun as horizons elapse)")
    else:
        print("  view      hzn   n    hit_rate  avg_return  avg_alpha")
        for r in rows:
            print(f"  {str(r['view']).ljust(9)} {str(r['horizon_days']).rjust(3)}  "
                  f"{str(r['n']).rjust(3)}   {str(r['hit_rate']).rjust(6)}    "
                  f"{str(r['avg_return']).rjust(8)}   {str(r['avg_alpha']).rjust(8)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
