"""A9 (2026-05-20) — Backfill 10-Q Item 2 MD&A extractions.

Walks existing 10-Q rows in `company_docs` that were ingested before
the docloader change in this PR (section='FILING' rows for 10-Q form)
and extracts the Part I Item 2 MD&A into a sibling
`section='ITEM_2_MDA_10Q'` row.

Without this backfill, `opportunities_engine.get_latest_opportunities`
keeps reading the most recent 10-K Item 7 only — for AAPL that means
the Oct 2025 10-K instead of the May 2026 10-Q.

Usage:
  PYTHONPATH=. python scripts/backfill_item_2_10q.py [--symbols=AAPL,MSFT] [--dry-run] [--limit=N]

The script is idempotent — runs only on rows where no
section='ITEM_2_MDA_10Q' row already exists for the same accession.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

from sqlalchemy import text

# Ensure app is importable
sys.path.insert(0, ".")

from app.db import get_engine
from app.engines.sec_section_parser import extract_item_2_mda_10q
from app.engines.docloader import (
    insert_company_doc_zero_embedding,
    DOCLOADER_INGEST_VERSION,
    ITEM_7_DB_CONTENT_MAX_CHARS,
)

log = logging.getLogger("backfill_item_2_10q")
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s",
)


def find_unparsed_10q_rows(conn, symbols: list[str] | None = None, limit: int = 500):
    """Return (id, symbol, accession_no, published_at, content) rows for
    10-Q filings whose Item 2 MD&A has not yet been extracted into a
    sibling section='ITEM_2_MDA_10Q' row for the same (symbol, accession)."""
    filters = ["cd.doc_type IN ('10-Q', '10-q')", "cd.section = 'FILING'", "cd.content IS NOT NULL"]
    params: dict = {"lim": int(limit)}
    if symbols:
        filters.append("UPPER(cd.symbol) = ANY(:syms)")
        params["syms"] = [s.strip().upper() for s in symbols]

    where = " AND ".join(filters)
    # Exclude rows whose Item 2 extraction already exists for the same
    # accession_no (read from metadata_json).
    sql = f"""
        SELECT cd.id, cd.symbol, cd.metadata_json, cd.published_at, cd.content
        FROM company_docs cd
        WHERE {where}
          AND NOT EXISTS (
            SELECT 1 FROM company_docs sib
            WHERE sib.symbol = cd.symbol
              AND sib.section = 'ITEM_2_MDA_10Q'
              AND sib.metadata_json->>'accession_no' = cd.metadata_json->>'accession_no'
          )
        ORDER BY cd.published_at DESC NULLS LAST
        LIMIT :lim
    """
    rows = conn.execute(text(sql), params).fetchall()
    return rows


def backfill(symbols: list[str] | None, dry_run: bool, limit: int) -> dict:
    eng = get_engine()
    stats = {
        "scanned": 0,
        "extracted": 0,
        "inserted": 0,
        "skipped_no_item_2": 0,
        "skipped_too_short": 0,
        "errors": 0,
    }
    with eng.connect() as conn:
        rows = find_unparsed_10q_rows(conn, symbols=symbols, limit=limit)
        log.info("backfill: %d 10-Q rows pending Item 2 extraction", len(rows))
        for row_id, symbol, md_raw, published_at, content in rows:
            stats["scanned"] += 1
            try:
                import json
                md = md_raw if isinstance(md_raw, dict) else (json.loads(md_raw or "{}"))
                accession = md.get("accession_no")
                used_url = md.get("used_url") or ""
                primary_document = md.get("primary_document") or ""
            except Exception:
                accession, used_url, primary_document = None, "", ""

            text_str = str(content or "")
            if len(text_str) < 5000:
                stats["skipped_too_short"] += 1
                continue
            try:
                item_2 = extract_item_2_mda_10q(text_str)
            except Exception as e:
                stats["errors"] += 1
                log.warning("extract failed symbol=%s id=%s err=%s", symbol, row_id, e)
                continue
            if not item_2:
                stats["skipped_no_item_2"] += 1
                continue
            stats["extracted"] += 1

            log.info(
                "extracted: %s accession=%s chars=%d filed=%s",
                symbol, accession, len(item_2), published_at,
            )
            if dry_run:
                continue

            try:
                item_2_md = {
                    "accession_no": accession,
                    "primary_document": primary_document,
                    "used_url": used_url,
                    "ingest_version": DOCLOADER_INGEST_VERSION,
                    "item_2_10q_source_chars": len(item_2),
                    "backfilled_at": datetime.now(timezone.utc).isoformat(),
                }
                item_2_persist = item_2[:ITEM_7_DB_CONTENT_MAX_CHARS]
                if len(item_2) > ITEM_7_DB_CONTENT_MAX_CHARS:
                    item_2_md["db_content_trimmed"] = True
                inserted, status = insert_company_doc_zero_embedding(
                    symbol=symbol,
                    doc_type="10-Q",
                    title=f"{symbol} 10-Q {accession or '?'} Item 2 MD&A (backfilled)",
                    source_url=used_url,
                    published_at=published_at,
                    content=item_2_persist,
                    target_run_ts=datetime.now(timezone.utc),
                    section="ITEM_2_MDA_10Q",
                    source="SEC",
                    metadata_json=item_2_md,
                    content_hash_text=item_2_persist,
                    max_chars=ITEM_7_DB_CONTENT_MAX_CHARS,
                )
                if inserted:
                    stats["inserted"] += 1
                    log.info("  inserted: status=%s", status)
                else:
                    log.info("  not inserted (duplicate/too_short): status=%s", status)
            except Exception as e:
                stats["errors"] += 1
                log.warning("insert failed symbol=%s err=%s", symbol, e)

            # Pace inserts to avoid DB contention with the live worker
            time.sleep(0.05)

    return stats


def main():
    parser = argparse.ArgumentParser(description="Backfill 10-Q Item 2 MD&A extractions")
    parser.add_argument("--symbols", type=str, default="",
                        help="Comma-separated symbols (default: all)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Extract + log without inserting")
    parser.add_argument("--limit", type=int, default=500,
                        help="Max rows to process this run")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or None
    log.info(
        "backfill_item_2_10q: symbols=%s dry_run=%s limit=%d",
        symbols or "ALL", args.dry_run, args.limit,
    )
    stats = backfill(symbols, args.dry_run, args.limit)
    log.info("done: %s", stats)


if __name__ == "__main__":
    main()
