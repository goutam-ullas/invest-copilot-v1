"""Load the instrument history the strategy lab measures against.

Usage (from services/api, with the venv active):

    PYTHONPATH=. python scripts/ingest_lab_series.py [--dir PATH]

Idempotent: re-running updates rows in place.
"""

from __future__ import annotations

import argparse
import json
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default=None, help="Directory of instrument CSVs")
    args = parser.parse_args()

    from app.engines.lab.ingest import run_ingest

    result = run_ingest(market_data_dir=args.dir)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
