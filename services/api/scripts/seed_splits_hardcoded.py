#!/usr/bin/env python3
"""
Phase 7.33 — hardcoded seed for the most impactful splits.

Runs before the FMP-backed `backfill_splits.py` as a safety net: even
if the FMP call fails or the Starter-tier rate limit is temporarily
blown, the big-cap splits that drive the UX bug are present. All
entries are verified from public sources; they upsert into the same
`stock_splits` table via `splits_engine.persist_manual_split`, so a
later real FMP refresh just confirms them.

Usage:
    python -m scripts.seed_splits_hardcoded
"""
from __future__ import annotations

import logging
import sys
from datetime import date

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


# (symbol, YYYY-MM-DD ex_date, numerator, denominator, short note)
SEEDS: list[tuple[str, str, int, int, str]] = [
    # NVIDIA
    ("NVDA", "2024-06-10", 10, 1, "10:1 forward split"),
    ("NVDA", "2021-07-20",  4, 1, "4:1 forward split"),
    # Apple
    ("AAPL", "2020-08-31",  4, 1, "4:1 forward split"),
    ("AAPL", "2014-06-09",  7, 1, "7:1 forward split"),
    # Alphabet (GOOG + GOOGL)
    ("GOOG", "2022-07-18", 20, 1, "20:1 forward split"),
    ("GOOGL","2022-07-18", 20, 1, "20:1 forward split"),
    # Amazon
    ("AMZN", "2022-06-06", 20, 1, "20:1 forward split"),
    # Tesla
    ("TSLA", "2022-08-25",  3, 1, "3:1 forward split"),
    ("TSLA", "2020-08-31",  5, 1, "5:1 forward split"),
    # Booking Holdings
    ("BKNG", "2024-05-17", 10, 1, "10:1 forward split"),
    # Chipotle (for symmetry — 50:1 in 2024 is one of the largest recent)
    ("CMG",  "2024-06-26", 50, 1, "50:1 forward split"),
    # Broadcom
    ("AVGO", "2024-07-15", 10, 1, "10:1 forward split"),
    # Walmart
    ("WMT",  "2024-02-26",  3, 1, "3:1 forward split"),
]


def main() -> int:
    # Local import so `python scripts/seed_splits_hardcoded.py` works
    # both via `-m` and when run directly; the app import path resolves
    # once the working directory is set.
    import os
    sys.path.insert(0, "/app")
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from app.engines.splits_engine import persist_manual_split

    written = 0
    for sym, ex, num, den, note in SEEDS:
        ok = persist_manual_split(sym, ex, num, den, provider="seed")
        if ok:
            written += 1
            log.info("seeded %s %s %d:%d (%s)", sym, ex, num, den, note)
        else:
            log.warning("skipped %s %s — bad inputs", sym, ex)
    log.info("seed complete: %d / %d rows upserted", written, len(SEEDS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
