#!/usr/bin/env python3
"""Run the segment-earnings Haiku extractor on a list of symbols.

Phase C runner (2026-05-16). The Phase C extractor engine reads each
symbol's latest 10-K Item 7 MD&A from `company_docs`, sends it to
Haiku with a structured-extraction prompt, then fuzzy-matches the
returned segment names against existing FMP rows in `company_segments`
and UPDATEs `operating_income` + `capex` on the matched rows.

Usage:
    PYTHONPATH=. python scripts/run_segment_earnings_batch.py
    PYTHONPATH=. python scripts/run_segment_earnings_batch.py --symbols=AMZN,GOOGL
    PYTHONPATH=. python scripts/run_segment_earnings_batch.py --tier=active_coverage

Default symbol set: the 8 default demo-portfolio stocks (tech_heavy
template in demo_seeder.py). Cost: ~$0.003 per symbol via Haiku;
total ~$0.024 for the default batch.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
)

from app.engines.segment_earnings_extractor import extract_segment_earnings  # noqa: E402

DEMO_SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "GOOGL",
    "META", "AMZN", "TSM", "AVGO",
]


def _load_tier_symbols(tier: str) -> list[str]:
    """Pull symbols from coverage_universe (active_coverage / watching)."""
    from app.db import get_engine
    from sqlalchemy import text
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text("SELECT symbol FROM coverage_universe WHERE tier = :t AND removed_at IS NULL"),
            {"t": tier},
        ).fetchall()
    return [str(r[0]) for r in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--symbols",
        type=str,
        default=None,
        help="Comma-separated symbol list. Default: the 8 demo stocks.",
    )
    parser.add_argument(
        "--tier",
        type=str,
        default=None,
        help="Coverage-universe tier: active_coverage | watching",
    )
    args = parser.parse_args(argv)

    if args.tier:
        symbols = _load_tier_symbols(args.tier)
    elif args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = DEMO_SYMBOLS

    print(f"\nRunning segment-earnings extractor on {len(symbols)} symbol(s): {symbols}\n")
    print("-" * 90)

    counts = {"ok": 0, "no_item_8_or_7": 0, "no_table": 0, "no_matches": 0, "no_fmp_segments": 0, "flag_off": 0, "other": 0}
    started = time.monotonic()

    for sym in symbols:
        t0 = time.monotonic()
        try:
            result = extract_segment_earnings(sym, region="us")
        except Exception as e:
            print(f"  {sym:6s}  EXCEPTION  {e}")
            counts["other"] += 1
            continue
        elapsed = time.monotonic() - t0

        if result.get("ok"):
            counts["ok"] += 1
            matched = result.get("matched_count", 0)
            inserted = result.get("inserted_count", 0)
            extracted = result.get("extracted_count", 0)
            skipped = result.get("skipped_unmatched_count", 0)
            src = result.get("source_section", "?")
            print(
                f"  {sym:6s}  OK         "
                f"matched={matched} inserted={inserted}/{extracted}  skipped={skipped}  "
                f"src={src}  ({elapsed:.1f}s)"
            )
        else:
            reason = result.get("reason", "other")
            if reason in counts:
                counts[reason] += 1
            else:
                counts["other"] += 1
            extra = ""
            if reason == "no_matches":
                extra = f"  extracted={result.get('extracted_count', 0)}"
            print(f"  {sym:6s}  SKIPPED    reason={reason}{extra}  ({elapsed:.1f}s)")

    total_elapsed = time.monotonic() - started
    print("-" * 90)
    print(f"\nBatch complete in {total_elapsed:.1f}s")
    print(f"Counts: {json.dumps(counts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
