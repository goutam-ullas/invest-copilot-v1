"""Backfill thin/empty filing_risk_factors rows by re-running extraction.

Identifies all symbols where the latest filing_risk_factors row has
<3 total items across the 6 categories, and re-runs extract_risks()
for each. The original extraction was likely a one-time bad Haiku
call; re-running against the same source content typically produces
substantive output.

MSFT spot-check: 0 items → 15 items on re-run.

Cost: ~$0.02 per Haiku call × 58 thin symbols = ~$1.20.
Run time: ~2-3 minutes total (sequential).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any

# Ensure flag is on for the import.
os.environ.setdefault("RISK_FACTORS_ENABLED", "1")

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.engines.risk_factors_engine import extract_risks  # noqa: E402


def find_thin_symbols(min_items: int = 3) -> list[tuple[str, int]]:
    """Return list of (symbol, total_items) for rows below `min_items`.
    One row per symbol — most recent by `as_of`."""
    eng = get_engine()
    sql = """
        WITH latest AS (
            SELECT symbol, MAX(as_of) AS as_of
            FROM filing_risk_factors
            GROUP BY symbol
        )
        SELECT
          frf.symbol,
          jsonb_array_length(COALESCE(frf.technology_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.regulatory_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.competitive_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.supply_chain_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.macro_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.operational_risk, '[]'::jsonb)) AS total_items
        FROM filing_risk_factors frf
        JOIN latest l ON l.symbol = frf.symbol AND l.as_of = frf.as_of
        WHERE
          jsonb_array_length(COALESCE(frf.technology_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.regulatory_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.competitive_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.supply_chain_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.macro_risk, '[]'::jsonb))
          + jsonb_array_length(COALESCE(frf.operational_risk, '[]'::jsonb))
          < :min_items
        ORDER BY total_items, frf.symbol
    """
    with eng.connect() as conn:
        rows = conn.execute(text(sql), {"min_items": min_items}).fetchall()
    return [(r[0], r[1]) for r in rows]


def total_items(risks: dict[str, Any] | None) -> int:
    if not isinstance(risks, dict):
        return 0
    cats = ("technology_risk", "regulatory_risk", "competitive_risk",
            "supply_chain_risk", "macro_risk", "operational_risk")
    return sum(len(risks.get(c) or []) for c in cats)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-items", type=int, default=3,
                        help="Backfill rows with fewer than this many total items.")
    parser.add_argument("--limit", type=int, default=None,
                        help="Optional cap on number of symbols to process.")
    parser.add_argument("--dry-run", action="store_true",
                        help="List candidates without invoking Haiku.")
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
        print("Nothing to backfill.")
        return 0

    summary = {
        "total": len(candidates),
        "improved": 0,        # before < min_items, after >= min_items
        "still_thin": 0,      # before < min_items, after still < min_items
        "no_change": 0,       # same total
        "regressed": 0,       # after total < before total
        "errors": 0,
        "details": [],
    }

    print()
    t0 = time.time()
    for i, (sym, before_n) in enumerate(candidates, 1):
        print(f"[{i}/{len(candidates)}] {sym} (was {before_n}) ...", end=" ", flush=True)
        try:
            result = extract_risks(sym)
        except Exception as e:
            print(f"ERROR: {e}")
            summary["errors"] += 1
            summary["details"].append({"symbol": sym, "before": before_n, "error": str(e)})
            continue

        if not result.get("ok"):
            print(f"skipped: {result.get('reason')}")
            summary["errors"] += 1
            summary["details"].append({
                "symbol": sym, "before": before_n, "reason": result.get("reason"),
            })
            continue

        after_n = total_items(result.get("risks"))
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
        summary["details"].append({
            "symbol": sym, "before": before_n, "after": after_n,
            "persisted": result.get("persisted"),
        })

    elapsed = time.time() - t0
    print()
    print(f"=== Backfill summary ({elapsed:.0f}s) ===")
    print(f"  total candidates:    {summary['total']}")
    print(f"  IMPROVED (≥{args.min_items}):   {summary['improved']}")
    print(f"  still thin:          {summary['still_thin']}")
    print(f"  no change:           {summary['no_change']}")
    print(f"  REGRESSED:           {summary['regressed']}")
    print(f"  errors:              {summary['errors']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
