#!/usr/bin/env python3
"""Backfill short_seller_reports from the curated feed registry.

Usage (from services/api, with venv active):
  PYTHONPATH=. .venv/bin/python scripts/backfill_short_seller.py

Sector-agnostic — every active feed is scraped and every entry is
symbol-matched against the active+watching coverage universe. UNIQUE
constraint on (symbol, report_url) makes re-runs idempotent.
"""
from __future__ import annotations

import os

# Engine respects SHORT_SELLER_ENGINE_ENABLED. For an explicit backfill we
# override to "1" so the runner doesn't no-op when prod has it off.
os.environ.setdefault("SHORT_SELLER_ENGINE_ENABLED", "1")

from app.engines.short_seller_engine import run_short_seller_refresh
from sqlalchemy import text
from app.db import get_engine


def main() -> None:
    print("Fetching all short-seller feeds + symbol-matching…")
    result = run_short_seller_refresh(region="us")
    print(f"Refresh result: {result}\n")

    # Verification readback — top firms + per-symbol counts.
    with get_engine().connect() as c:
        firm_counts = c.execute(text(
            "SELECT short_seller_firm, COUNT(*) FROM short_seller_reports "
            "GROUP BY short_seller_firm ORDER BY COUNT(*) DESC LIMIT 15"
        )).fetchall()
        sym_counts = c.execute(text(
            "SELECT symbol, COUNT(*) FROM short_seller_reports "
            "GROUP BY symbol ORDER BY COUNT(*) DESC LIMIT 20"
        )).fetchall()

    print("Top firms by report count:")
    for f, n in firm_counts:
        print(f"  {f:40s} {n}")
    print("\nTop symbols with short-seller reports:")
    for s, n in sym_counts:
        print(f"  {s:8s} {n}")


if __name__ == "__main__":
    main()
