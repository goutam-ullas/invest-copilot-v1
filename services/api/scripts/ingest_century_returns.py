"""Land the deep asset-return history into the warehouse.

Usage (from services/api, with the venv active):

    PYTHONPATH=. python scripts/ingest_century_returns.py [--csv PATH]

Idempotent: re-running updates rows in place rather than duplicating them.
"""

from __future__ import annotations

import argparse
import json
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", default=None, help="Path to the JST normalized extract")
    args = parser.parse_args()

    from app.engines.century.extend import build_regional_equity, run_extend
    from app.engines.century.jst_ingest import run_ingest

    # Order matters. The regional blends average the per-country equity rows,
    # and the commodity series is re-based onto the US bill rate — both of
    # which JST has to have landed first.
    results = {"jst": run_ingest(csv_path=args.csv)}
    if results["jst"].get("ok"):
        results["extend"] = run_extend()
        results["regional"] = build_regional_equity()
    print(json.dumps(results, indent=2, sort_keys=True))
    return 0 if all(r.get("ok") for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
