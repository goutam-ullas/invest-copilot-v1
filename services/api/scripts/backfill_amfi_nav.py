#!/usr/bin/env python3
"""
backfill_amfi_nav.py — populate Indian mutual fund NAV history from AMFI.

AMFI's history endpoint rejects wide date ranges, so this walks the requested
span in chunks and reports each one. Chunks are independent: a failure is
logged and the walk continues, because a single bad window should not cost the
whole backfill. The final summary reports what failed so it can be re-run for
just those dates.

Run locally (from services/api, venv active):
    PYTHONPATH=. python scripts/backfill_amfi_nav.py --start 2006-04-01 --end 2026-08-22

Refresh today's NAVs only (the daily path — no date arguments):
    PYTHONPATH=. python scripts/backfill_amfi_nav.py --daily

On the Fly machine, piped over stdin so no deploy is needed:
    fly ssh console -a api-morning-silence-6501 \
      -C "/bin/sh -lc 'cd /app && PYTHONPATH=. python3 -'" < scripts/backfill_amfi_nav.py

Note: a full 2006-present backfill is tens of thousands of scheme-days across
~80 chunks. Expect it to take a while and to be re-run; it is idempotent.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from app.engines.amfi_nav import (
    AMFI_HISTORY_MAX_DAYS,
    backfill_nav_history,
    refresh_scheme_list,
)


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _chunks(start: date, end: date, size_days: int):
    """Yield (chunk_start, chunk_end) windows no wider than the endpoint allows."""
    cursor = start
    step = timedelta(days=max(1, size_days))
    while cursor <= end:
        chunk_end = min(cursor + step - timedelta(days=1), end)
        yield cursor, chunk_end
        cursor = chunk_end + timedelta(days=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daily", action="store_true", help="ingest today's NAVAll dump only")
    parser.add_argument("--start", type=_parse_date, help="YYYY-MM-DD")
    parser.add_argument("--end", type=_parse_date, help="YYYY-MM-DD")
    parser.add_argument(
        "--chunk-days",
        type=int,
        default=AMFI_HISTORY_MAX_DAYS,
        help=f"window size per request (default {AMFI_HISTORY_MAX_DAYS})",
    )
    args = parser.parse_args()

    if args.daily:
        result = refresh_scheme_list()
        print(f"daily refresh: {result}")
        return 0 if result.get("ok") else 1

    if not args.start or not args.end:
        parser.error("--start and --end are required unless --daily is given")
    if args.end < args.start:
        parser.error("--end must not precede --start")

    windows = list(_chunks(args.start, args.end, args.chunk_days))
    print(f"backfilling {args.start} → {args.end} in {len(windows)} chunk(s)")

    total_navs = 0
    failures: list[tuple[date, date, str]] = []

    for index, (chunk_start, chunk_end) in enumerate(windows, start=1):
        result = backfill_nav_history(chunk_start, chunk_end)
        if result.get("ok"):
            navs = result.get("navs_written", 0)
            total_navs += navs
            print(f"  [{index}/{len(windows)}] {chunk_start} → {chunk_end}: {navs} navs")
        else:
            error = str(result.get("error"))
            failures.append((chunk_start, chunk_end, error))
            print(
                f"  [{index}/{len(windows)}] {chunk_start} → {chunk_end}: FAILED ({error})",
                file=sys.stderr,
            )

    print(f"\ndone: {total_navs} navs written, {len(failures)} chunk(s) failed")
    if failures:
        print("re-run these windows:", file=sys.stderr)
        for chunk_start, chunk_end, error in failures:
            print(
                f"  --start {chunk_start} --end {chunk_end}   # {error}",
                file=sys.stderr,
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
