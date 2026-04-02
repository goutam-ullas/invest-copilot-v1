"""
Audit screen_results sectors against the GICS map.

Usage:
    PYTHONPATH=. python scripts/audit_sectors.py          # uses DATABASE_URL / NEON_CONN_STR
    PYTHONPATH=. python scripts/audit_sectors.py --fix     # also UPDATE screen_results with corrections

Reports all symbols whose DB sector differs from the canonical GICS mapping.
"""
from __future__ import annotations

import argparse
import logging
import sys

from sqlalchemy import text

from app.db import get_engine
from app.data.sector_overrides import audit_sectors, apply_sector_override

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit DB sectors against GICS map")
    parser.add_argument("--fix", action="store_true", help="Update screen_results with corrections")
    args = parser.parse_args()

    eng = get_engine()

    # Fetch all distinct (symbol, sector) from screen_results
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol, sector FROM screen_results "
            "WHERE sector IS NOT NULL AND sector != 'Unknown' "
            "ORDER BY symbol"
        )).fetchall()

    symbols_sectors = [(r[0], r[1]) for r in rows]
    log.info("Loaded %d distinct symbol-sector pairs from screen_results", len(symbols_sectors))

    mismatches = audit_sectors(symbols_sectors)

    if not mismatches:
        log.info("No mismatches found — all DB sectors match GICS map.")
        return

    log.info("\n=== %d SECTOR MISMATCHES FOUND ===\n", len(mismatches))
    log.info("%-8s  %-25s  %-25s  %s", "SYMBOL", "CURRENT (DB)", "EXPECTED (GICS)", "SOURCE")
    log.info("-" * 90)
    for m in mismatches:
        log.info("%-8s  %-25s  %-25s  %s", m["symbol"], m["current"], m["expected"], m["source"])

    if args.fix:
        log.info("\n--- Applying fixes ---")
        fixed = 0
        with eng.connect() as conn:
            for m in mismatches:
                sector, industry = apply_sector_override(m["symbol"], m["current"], None)
                conn.execute(text(
                    "UPDATE screen_results SET sector = :sector "
                    "WHERE symbol = :sym AND sector = :old_sector"
                ), {"sector": sector, "sym": m["symbol"], "old_sector": m["current"]})
                fixed += 1
            conn.commit()
        log.info("Fixed %d rows in screen_results.", fixed)
    else:
        log.info("\nRun with --fix to update screen_results in the database.")


if __name__ == "__main__":
    main()
