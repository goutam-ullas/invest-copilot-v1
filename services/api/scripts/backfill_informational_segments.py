"""Backfill informational segment disclosures from Item 7 MD&A.

Phase H4 follow-up (2026-05-17). Runs `extract_informational_segments`
for foreign filers / single-reportable-segment companies that have
useful alternate-axis revenue disclosures (technology nodes, platform
mix, product lines) buried in MD&A.

Idempotent: helper `_has_reportable_segments` skips symbols that
already have ≥2 reportable rows from FMP that aren't catch-all/
[member] stubs.

Usage:
    PYTHONPATH=. python -m scripts.backfill_informational_segments --symbols TSM
    PYTHONPATH=. python -m scripts.backfill_informational_segments --eligible-only --limit 50
    PYTHONPATH=. python -m scripts.backfill_informational_segments --symbols TSM --dry-run
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

_env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip("'").strip('"').split(" #")[0].strip())

log = logging.getLogger("backfill_informational_segments")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--eligible-only", action="store_true")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.engines.informational_segments_extractor import (
        extract_informational_segments,
    )

    symbols: list[str]
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    elif args.eligible_only:
        from app.engines.analysis_eligibility import get_analysis_eligible_symbols
        symbols = list(get_analysis_eligible_symbols(region="us"))[: args.limit]
    else:
        # Default: 20-F filers + known single-reportable-segment names
        # that nonetheless disclose informative breakdowns in MD&A.
        symbols = ["TSM", "BABA", "JD", "NIO", "TSLA", "AAPL"][: args.limit]

    log.info("processing %d symbols: %s", len(symbols), symbols)

    counts = {"ok": 0, "skipped": 0, "error": 0}
    for i, sym in enumerate(symbols, 1):
        if args.dry_run:
            log.info("[%d/%d] %s: [DRY] would extract", i, len(symbols), sym)
            counts["skipped"] += 1
            continue
        try:
            r = extract_informational_segments(sym)
            if r.get("ok"):
                counts["ok"] += 1
                log.info(
                    "[%d/%d] %s: OK axis=%s inserted=%d",
                    i, len(symbols), sym,
                    r.get("axis"), r.get("inserted_count", 0),
                )
            else:
                counts["skipped"] += 1
                log.info("[%d/%d] %s: skip reason=%s", i, len(symbols), sym, r.get("reason"))
        except Exception as e:
            counts["error"] += 1
            log.warning("[%d/%d] %s: error %s", i, len(symbols), sym, e)

    log.info("backfill summary: %s", counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
