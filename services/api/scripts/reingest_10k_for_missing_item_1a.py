"""A9.c V2 — Re-ingest 10-Ks from EDGAR for symbols missing Item 1A / Item 1 extraction.

A9.c V1 (backfill_10k_sections.py) re-parsed STORED FILING content but
couldn't recover Item 1A / Item 1 because the stored content for those
pre-existing rows was truncated past Item 7. This script does a FRESH
docloader pass against EDGAR — pulls the latest 10-K HTML and lets
docloader re-extract all sections with the current char budgets
(60k Item 1A, 80k Item 7, 40k Item 1).

Uses `force_ingest_symbol()` which:
- Bypasses MISSING_ONLY universe-filter skip
- Calls SEC EDGAR for the latest 10-K HTML
- Runs the full section-extraction pipeline
- Persists section rows with current budgets

Pace: 5s sleep between symbols to respect SEC's 10 req/sec ceiling +
keep the live worker's request budget intact. ~715 symbols × 5s
between = ~60 min wall-clock for the full batch.

Usage:
  flyctl ssh console -C "bash -lc 'cd /app && PYTHONPATH=. \\
    python scripts/reingest_10k_for_missing_item_1a.py [--symbols=X,Y] [--limit=N]'"
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, ".")

from sqlalchemy import text

from app.db import get_engine
from app.engines.docloader import force_ingest_symbol

log = logging.getLogger("reingest_10k_item_1a")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


def find_symbols_missing_item_1a(conn, limit: int = 1000) -> list[str]:
    """Return symbols that have a 10-K FILING row but no Item 1A sibling
    for that same accession. The unparsed-pending set from A9.c V1."""
    rows = conn.execute(text("""
        SELECT DISTINCT cd.symbol
        FROM company_docs cd
        WHERE cd.doc_type IN ('10-K', '10-k')
          AND cd.section = 'FILING'
          AND NOT EXISTS (
            SELECT 1 FROM company_docs sib
            WHERE sib.symbol = cd.symbol
              AND sib.section = 'ITEM_1A_RISK_FACTORS'
              AND sib.metadata_json->>'accession_no' = cd.metadata_json->>'accession_no'
          )
        ORDER BY cd.symbol
        LIMIT :lim
    """), {"lim": int(limit)}).fetchall()
    return [r[0] for r in rows]


def main():
    parser = argparse.ArgumentParser(description="Re-ingest 10-K for symbols missing Item 1A")
    parser.add_argument("--symbols", type=str, default="",
                        help="Comma-separated symbol list (overrides auto-discovery)")
    parser.add_argument("--limit", type=int, default=200,
                        help="Max symbols to process this run (default 200, full universe ~715)")
    parser.add_argument("--sleep", type=float, default=5.0,
                        help="Seconds between symbol fetches (SEC rate-limit safety)")
    args = parser.parse_args()

    explicit_syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    eng = get_engine()
    if explicit_syms:
        symbols = explicit_syms
    else:
        with eng.connect() as conn:
            symbols = find_symbols_missing_item_1a(conn, limit=args.limit)
    log.info("reingest_10k_for_missing_item_1a: %d symbols", len(symbols))

    stats = {
        "scanned": 0,
        "ok": 0,
        "errors": 0,
        "no_cik": 0,
        "no_filings": 0,
        "item_1a_inserted": 0,
        "item_7_inserted": 0,
        "item_1_inserted": 0,
    }
    for i, sym in enumerate(symbols, start=1):
        stats["scanned"] += 1
        try:
            r = force_ingest_symbol(sym, region="us", forms=("10-K",), max_filings_per_form=1)
        except Exception as e:
            stats["errors"] += 1
            log.warning("[%d/%d] %s force_ingest threw: %s", i, len(symbols), sym, e)
            time.sleep(args.sleep)
            continue
        if not r.get("ok"):
            err = r.get("error", "")
            if "no CIK" in err.lower():
                stats["no_cik"] += 1
            elif "no eligible filings" in err.lower():
                stats["no_filings"] += 1
            else:
                stats["errors"] += 1
            log.info("[%d/%d] %s skipped: %s", i, len(symbols), sym, err)
            time.sleep(args.sleep)
            continue
        stats["ok"] += 1
        filings = r.get("filings") or []
        per_sym = {"1a": 0, "7": 0, "1": 0}
        for f in filings:
            sec_map = f.get("sections") or {}
            if sec_map.get("ITEM_1A_RISK_FACTORS") == "inserted":
                stats["item_1a_inserted"] += 1
                per_sym["1a"] += 1
            if sec_map.get("ITEM_7_MDA") == "inserted":
                stats["item_7_inserted"] += 1
                per_sym["7"] += 1
            if sec_map.get("ITEM_1_BUSINESS") == "inserted":
                stats["item_1_inserted"] += 1
                per_sym["1"] += 1
        log.info(
            "[%d/%d] %s ok | filings=%d  1A=%d  7=%d  1=%d",
            i, len(symbols), sym, len(filings),
            per_sym["1a"], per_sym["7"], per_sym["1"],
        )
        time.sleep(args.sleep)

    log.info("done: %s", stats)


if __name__ == "__main__":
    main()
