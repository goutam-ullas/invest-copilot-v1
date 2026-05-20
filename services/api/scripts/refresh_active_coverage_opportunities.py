"""Refresh the bull-side filing_opportunities row for every symbol in
the `active_coverage` tier after the A9.b 10-Q Item 2 backfill.

For each symbol, this triggers `opportunities_engine.extract_opportunities`
which:
  1. Reads the most-recent MD&A from company_docs (now preferring
     ITEM_2_MDA_10Q when newer than ITEM_7_MDA).
  2. Sends to Haiku for structured bull-side signal extraction.
  3. Writes a new row to filing_opportunities with the 10-Q's as_of
     and accession_no.

Cost: ~$0.001 per symbol (Haiku). For ~20 active_coverage symbols
that's ~$0.02 total. The script reports per-symbol status so failures
are visible.
"""

from __future__ import annotations

import sys
import time

sys.path.insert(0, ".")

from app.engines.opportunities_engine import extract_opportunities
from app.engines.coverage_manager import get_all_active_coverage_symbols


def main():
    syms = get_all_active_coverage_symbols(region="us")
    print(f"refresh_active_coverage_opportunities: {len(syms)} active_coverage symbols")
    stats = {"ok": 0, "skipped": 0, "errors": 0}
    for sym in syms:
        try:
            r = extract_opportunities(sym, region="us")
            if r.get("ok"):
                stats["ok"] += 1
                print(
                    f"  {sym:8s}  as_of={r.get('filed_at')}  "
                    f"accession={r.get('accession')}  persisted={r.get('persisted')}"
                )
            else:
                stats["skipped"] += 1
                print(f"  {sym:8s}  SKIPPED: {r.get('reason') or r.get('error')}")
        except Exception as e:
            stats["errors"] += 1
            print(f"  {sym:8s}  ERROR: {e}")
        # Light pacing — Haiku rate limits don't kick in for ~20
        # calls but be polite.
        time.sleep(0.5)
    print(f"\ndone: {stats}")


if __name__ == "__main__":
    main()
