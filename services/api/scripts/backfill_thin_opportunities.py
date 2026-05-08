"""Backfill thin/empty filing_opportunities rows by re-running extraction.

Mirrors backfill_thin_risks.py — identifies rows where the latest
filing_opportunities row has <3 total items across the 5 categories
(technology_opportunity / regulatory_tailwind / market_expansion /
demand_tailwind / competitive_advantage), and re-runs extract_opportunities()
for each.

Cost: ~$0.02 per Haiku call × N candidates. Run sequentially.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any

os.environ.setdefault("OPPORTUNITIES_ENABLED", "1")

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.engines.opportunities_engine import extract_opportunities  # noqa: E402

CATS = (
    "technology_opportunity",
    "regulatory_tailwind",
    "market_expansion",
    "demand_tailwind",
    "competitive_advantage",
)


def find_thin_symbols(min_items: int = 3) -> list[tuple[str, int]]:
    """Return list of (symbol, total_items) for rows below `min_items`."""
    eng = get_engine()
    sum_expr = " + ".join(
        f"jsonb_array_length(COALESCE(fo.{c}, '[]'::jsonb))" for c in CATS
    )
    sql = f"""
        WITH latest AS (
            SELECT symbol, MAX(as_of) AS as_of
            FROM filing_opportunities
            GROUP BY symbol
        )
        SELECT
          fo.symbol,
          {sum_expr} AS total_items
        FROM filing_opportunities fo
        JOIN latest l ON l.symbol = fo.symbol AND l.as_of = fo.as_of
        WHERE ({sum_expr}) < :min_items
        ORDER BY total_items, fo.symbol
    """
    with eng.connect() as conn:
        rows = conn.execute(text(sql), {"min_items": min_items}).fetchall()
    return [(r[0], r[1]) for r in rows]


def total_items(opps: dict[str, Any] | None) -> int:
    if not isinstance(opps, dict):
        return 0
    return sum(len(opps.get(c) or []) for c in CATS)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-items", type=int, default=3)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    candidates = find_thin_symbols(args.min_items)
    if args.limit:
        candidates = candidates[: args.limit]

    print(f"Found {len(candidates)} candidates "
          f"(rows with <{args.min_items} total items).")

    if args.dry_run:
        for sym, n in candidates:
            print(f"  {sym}: {n}")
        return 0

    if not candidates:
        return 0

    summary = {
        "total": len(candidates),
        "improved": 0, "still_thin": 0, "no_change": 0,
        "regressed": 0, "errors": 0,
    }
    t0 = time.time()
    for i, (sym, before_n) in enumerate(candidates, 1):
        print(f"[{i}/{len(candidates)}] {sym} (was {before_n}) ...", end=" ", flush=True)
        try:
            result = extract_opportunities(sym)
        except Exception as e:
            print(f"ERROR: {e}")
            summary["errors"] += 1
            continue

        if not result.get("ok"):
            print(f"skipped: {result.get('reason')}")
            summary["errors"] += 1
            continue

        after_n = total_items(result.get("opportunities"))
        if after_n >= args.min_items and before_n < args.min_items:
            summary["improved"] += 1
            tag = "✓ IMPROVED"
        elif after_n < before_n:
            summary["regressed"] += 1
            tag = "✗ REGRESSED"
        elif after_n == before_n:
            summary["no_change"] += 1
            tag = "  no change"
        else:
            summary["still_thin"] += 1
            tag = "  still thin"
        print(f"{tag} ({before_n} → {after_n} items)")

    elapsed = time.time() - t0
    print()
    print(f"=== Backfill summary ({elapsed:.0f}s) ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
