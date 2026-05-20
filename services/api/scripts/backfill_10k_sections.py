"""A9.c (2026-05-21) — Backfill 10-K Item 7 / 1A / 1 sections.

The earlier filings probe found that ~735 of ~1395 symbols have a
10-K FILING row in `company_docs` but no sibling extraction for
Item 7 MD&A / Item 1A Risk Factors / Item 1 Business. These rows
were ingested before docloader's section-extraction block landed,
so they sit in the DB with only the full FILING content available.

This backfill re-runs the existing
sec_section_parser.extract_item_1a / extract_item_7 / extract_item_1
extractors against the stored FILING text and persists any extracts
that succeed (>= the per-section min char threshold).

Idempotent — skips rows where the sibling section already exists for
the same accession_no. Rate-limited at 50ms between inserts so the
live worker isn't starved.

Usage (run via flyctl ssh):
  PYTHONPATH=. python scripts/backfill_10k_sections.py [--symbols=X,Y] [--dry-run] [--limit=N]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, ".")

from sqlalchemy import text

from app.db import get_engine
from app.engines.sec_section_parser import (
    extract_item_1a,
    extract_item_7,
    extract_item_1,
    extract_item_8_segment,
)
from app.engines.docloader import (
    insert_company_doc_zero_embedding,
    DOCLOADER_INGEST_VERSION,
    ITEM_1A_DB_CONTENT_MAX_CHARS,
    ITEM_7_DB_CONTENT_MAX_CHARS,
    ITEM_1_DB_CONTENT_MAX_CHARS,
    ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS,
)

log = logging.getLogger("backfill_10k_sections")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


# Per-section extraction config — list of (section_label, extract_fn,
# max_chars). Order matters only for logging.
_SECTIONS = [
    ("ITEM_1A_RISK_FACTORS", extract_item_1a, ITEM_1A_DB_CONTENT_MAX_CHARS),
    ("ITEM_7_MDA", extract_item_7, ITEM_7_DB_CONTENT_MAX_CHARS),
    ("ITEM_1_BUSINESS", extract_item_1, ITEM_1_DB_CONTENT_MAX_CHARS),
    ("ITEM_8_SEGMENT_INFORMATION", extract_item_8_segment, ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS),
]


def find_unparsed_10k_rows(conn, symbols: list[str] | None = None, limit: int = 500):
    """Return (id, symbol, metadata, published_at, content) rows for
    10-K FILING rows whose section siblings don't exist."""
    filters = ["cd.doc_type IN ('10-K', '10-k')", "cd.section = 'FILING'", "cd.content IS NOT NULL"]
    params: dict = {"lim": int(limit)}
    if symbols:
        filters.append("UPPER(cd.symbol) = ANY(:syms)")
        params["syms"] = [s.strip().upper() for s in symbols]
    where = " AND ".join(filters)
    # Pick 10-Ks where AT LEAST ONE of the four sibling sections is
    # missing for the same accession. NOT EXISTS for one section is
    # enough — the per-section loop below decides what to extract per
    # row.
    sql = f"""
        SELECT cd.id, cd.symbol, cd.metadata_json, cd.published_at, cd.content
        FROM company_docs cd
        WHERE {where}
          AND (
            NOT EXISTS (SELECT 1 FROM company_docs s WHERE s.symbol=cd.symbol
                        AND s.section='ITEM_1A_RISK_FACTORS'
                        AND s.metadata_json->>'accession_no' = cd.metadata_json->>'accession_no')
            OR NOT EXISTS (SELECT 1 FROM company_docs s WHERE s.symbol=cd.symbol
                           AND s.section='ITEM_7_MDA'
                           AND s.metadata_json->>'accession_no' = cd.metadata_json->>'accession_no')
            OR NOT EXISTS (SELECT 1 FROM company_docs s WHERE s.symbol=cd.symbol
                           AND s.section='ITEM_1_BUSINESS'
                           AND s.metadata_json->>'accession_no' = cd.metadata_json->>'accession_no')
          )
        ORDER BY cd.published_at DESC NULLS LAST
        LIMIT :lim
    """
    return conn.execute(text(sql), params).fetchall()


def _sibling_exists(conn, symbol: str, accession: str | None, section: str) -> bool:
    if not accession:
        return False
    r = conn.execute(text("""
        SELECT 1 FROM company_docs
        WHERE symbol = :sym AND section = :section
          AND metadata_json->>'accession_no' = :acc
        LIMIT 1
    """), {"sym": symbol, "section": section, "acc": accession}).fetchone()
    return bool(r)


def backfill(symbols: list[str] | None, dry_run: bool, limit: int) -> dict:
    eng = get_engine()
    stats: dict[str, int] = {
        "scanned": 0,
        "errors": 0,
    }
    for sec_label, _, _ in _SECTIONS:
        stats[f"extracted_{sec_label}"] = 0
        stats[f"inserted_{sec_label}"] = 0
        stats[f"skipped_existed_{sec_label}"] = 0
        stats[f"skipped_no_extract_{sec_label}"] = 0

    with eng.connect() as conn:
        rows = find_unparsed_10k_rows(conn, symbols=symbols, limit=limit)
        log.info("backfill_10k_sections: %d 10-K rows pending some extraction", len(rows))
        for row_id, symbol, md_raw, published_at, content in rows:
            stats["scanned"] += 1
            try:
                md = md_raw if isinstance(md_raw, dict) else (json.loads(md_raw or "{}"))
                accession = md.get("accession_no")
                used_url = md.get("used_url") or ""
                primary_document = md.get("primary_document") or ""
            except Exception:
                accession, used_url, primary_document = None, "", ""

            text_str = str(content or "")
            if len(text_str) < 10000:
                # 10-K FILING content < 10k is too short — probably a
                # truncated stub. Skip all sections.
                continue

            for section, extract_fn, max_chars in _SECTIONS:
                # Idempotency check
                if _sibling_exists(conn, symbol, accession, section):
                    stats[f"skipped_existed_{section}"] += 1
                    continue
                try:
                    extracted = extract_fn(text_str)
                except Exception as e:
                    stats["errors"] += 1
                    log.warning("extract %s for %s/%s failed: %s", section, symbol, accession, e)
                    continue
                if not extracted:
                    stats[f"skipped_no_extract_{section}"] += 1
                    continue
                stats[f"extracted_{section}"] += 1
                if dry_run:
                    continue
                try:
                    md_out = {
                        "accession_no": accession,
                        "primary_document": primary_document,
                        "used_url": used_url,
                        "ingest_version": DOCLOADER_INGEST_VERSION,
                        f"{section.lower()}_source_chars": len(extracted),
                        "backfilled_at": datetime.now(timezone.utc).isoformat(),
                    }
                    persist = extracted[:max_chars]
                    if len(extracted) > max_chars:
                        md_out["db_content_trimmed"] = True
                    inserted, status = insert_company_doc_zero_embedding(
                        symbol=symbol,
                        doc_type="10-K",
                        title=f"{symbol} 10-K {accession or '?'} {section} (backfilled)",
                        source_url=used_url,
                        published_at=published_at,
                        content=persist,
                        target_run_ts=datetime.now(timezone.utc),
                        section=section,
                        source="SEC",
                        metadata_json=md_out,
                        content_hash_text=persist,
                        max_chars=max_chars,
                    )
                    if inserted:
                        stats[f"inserted_{section}"] += 1
                except Exception as e:
                    stats["errors"] += 1
                    log.warning("insert %s for %s failed: %s", section, symbol, e)
                time.sleep(0.03)

    return stats


def main():
    parser = argparse.ArgumentParser(description="Backfill 10-K Item 7 / 1A / 1 sections")
    parser.add_argument("--symbols", type=str, default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()

    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or None
    log.info("backfill_10k_sections: symbols=%s dry_run=%s limit=%d",
             syms or "ALL", args.dry_run, args.limit)
    stats = backfill(syms, args.dry_run, args.limit)
    # Summarize
    log.info("done: %s", {k: v for k, v in stats.items() if v > 0})


if __name__ == "__main__":
    main()
