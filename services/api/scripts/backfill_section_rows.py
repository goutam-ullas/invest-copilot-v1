"""Backfill missing section rows (ITEM_1A_RISK_FACTORS / ITEM_7_MDA /
ITEM_1_BUSINESS) for symbols whose 10-K was ingested before section-aware
extraction was wired up. Reads source_url from the existing FILING row,
re-fetches HTML from EDGAR, runs the section parser, and inserts the
section rows via insert_company_doc_zero_embedding (which now respects
the per-section max_chars caps).

Targets symbols that have a 10-K FILING row but no ITEM_1A_RISK_FACTORS
row. Idempotent — re-runs upsert via doc_hash; identical content returns
'duplicate' and is a no-op.

Cost: SEC EDGAR is free. ~10-15s per symbol (HTML fetch + parse).
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

import requests
from sqlalchemy import text

from app.db import get_engine
from app.engines.docloader import (
    insert_company_doc_zero_embedding,
    ITEM_1A_DB_CONTENT_MAX_CHARS,
    ITEM_7_DB_CONTENT_MAX_CHARS,
    ITEM_1_DB_CONTENT_MAX_CHARS,
)
from app.engines.sec_section_parser import (
    extract_item_1a,
    extract_item_7,
    extract_item_1,
)

logging.basicConfig(level=logging.WARNING, format="%(message)s")
log = logging.getLogger("backfill_sections")

HEADERS = {
    "User-Agent": "DawoResearch/1.0 (contact@example.com)",
    "Accept": "text/html",
    "Accept-Encoding": "gzip, deflate",
}


def find_targets(symbols: list[str] | None = None) -> list[tuple]:
    """Return (symbol, source_url, accession_no, published_at, doc_type) rows
    for symbols whose latest 10-K FILING row has no matching
    ITEM_1A_RISK_FACTORS row."""
    eng = get_engine()
    sql = """
        WITH have_section AS (
            SELECT DISTINCT symbol
            FROM company_docs
            WHERE section = 'ITEM_1A_RISK_FACTORS' AND doc_type = '10-K'
        ),
        latest_filing AS (
            SELECT DISTINCT ON (cd.symbol)
              cd.symbol,
              cd.source_url,
              cd.metadata_json->>'accession_no' AS accession_no,
              cd.published_at,
              cd.doc_type
            FROM company_docs cd
            WHERE cd.section = 'FILING' AND cd.doc_type = '10-K'
              AND cd.source_url IS NOT NULL
              AND cd.source_url LIKE '%sec.gov%'
            ORDER BY cd.symbol, cd.published_at DESC NULLS LAST
        )
        SELECT lf.symbol, lf.source_url, lf.accession_no, lf.published_at, lf.doc_type
        FROM latest_filing lf
        LEFT JOIN have_section hs ON hs.symbol = lf.symbol
        WHERE hs.symbol IS NULL
    """
    with eng.connect() as conn:
        rows = conn.execute(text(sql)).fetchall()
    targets = [(r[0], r[1], r[2], r[3], r[4]) for r in rows]
    if symbols:
        wanted = {s.strip().upper() for s in symbols}
        targets = [t for t in targets if t[0] in wanted]
    return targets


def fetch_html(url: str) -> str | None:
    try:
        r = requests.get(url, headers=HEADERS, timeout=45)
    except Exception as e:
        log.warning("fetch error %s: %s", url, e)
        return None
    if r.status_code != 200:
        return None
    return r.text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", type=str, default=None,
                        help="Comma-separated symbols. Default: all eligible.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--sleep", type=float, default=0.2,
                        help="Seconds between symbols to respect SEC rate limits.")
    args = parser.parse_args()

    syms = None
    if args.symbols:
        syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    targets = find_targets(syms)
    if args.limit:
        targets = targets[: args.limit]

    print(f"Found {len(targets)} symbols missing section rows.")
    if args.dry_run:
        for sym, url, acc, _, _ in targets:
            print(f"  {sym} {acc} {url}")
        return 0
    if not targets:
        return 0

    summary = {
        "total": len(targets), "fetched": 0, "fetch_failed": 0,
        "section_inserted": 0, "section_missing": 0, "errors": 0,
    }
    t0 = time.time()
    for i, (sym, url, accession, published_at, doc_type) in enumerate(targets, 1):
        print(f"[{i}/{len(targets)}] {sym} ({accession or '?'}) ...", end=" ", flush=True)
        html = fetch_html(url)
        if not html:
            print("FETCH FAILED")
            summary["fetch_failed"] += 1
            time.sleep(args.sleep)
            continue
        summary["fetched"] += 1

        sections_inserted = 0
        sections_missing = 0
        for parser_fn, section_name, cap in (
            (extract_item_1a, "ITEM_1A_RISK_FACTORS", ITEM_1A_DB_CONTENT_MAX_CHARS),
            (extract_item_7, "ITEM_7_MDA", ITEM_7_DB_CONTENT_MAX_CHARS),
            (extract_item_1, "ITEM_1_BUSINESS", ITEM_1_DB_CONTENT_MAX_CHARS),
        ):
            try:
                section_text = parser_fn(html)
            except Exception as e:
                section_text = None
                log.warning("%s %s parser error: %s", sym, section_name, e)
            if not section_text:
                sections_missing += 1
                continue
            try:
                inserted, status = insert_company_doc_zero_embedding(
                    symbol=sym,
                    doc_type=doc_type,
                    title=f"{sym} {doc_type} {accession or 'unk'} {section_name}",
                    source_url=url,
                    published_at=published_at,
                    content=section_text,
                    target_run_ts=published_at,
                    section=section_name,
                    source="SEC",
                    metadata_json={
                        "accession_no": accession,
                        "ingested_by": "backfill_section_rows",
                        f"{section_name.lower()}_source_chars": len(section_text),
                    },
                    content_hash_text=section_text[:cap],
                    max_chars=cap,
                )
                if inserted or status == "duplicate":
                    sections_inserted += 1
            except Exception as e:
                log.warning("%s %s insert error: %s", sym, section_name, e)
                summary["errors"] += 1

        summary["section_inserted"] += sections_inserted
        summary["section_missing"] += sections_missing
        print(f"sections: {sections_inserted}/3 inserted, {sections_missing}/3 missing")
        time.sleep(args.sleep)

    elapsed = time.time() - t0
    print()
    print(f"=== Backfill summary ({elapsed:.0f}s) ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
