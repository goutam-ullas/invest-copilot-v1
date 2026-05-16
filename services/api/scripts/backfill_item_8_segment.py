"""One-off backfill: extract Item 8 Segment Information note from
existing 10-K filings and emit a new ITEM_8_SEGMENT_INFORMATION row
per (symbol, accession).

Phase F (2026-05-16). Mirrors `backfill_item_7.py`. Reads each
10-K's raw HTML from S3 (object_store) or re-fetches from SEC EDGAR
when S3 is text-only, then runs `extract_item_8_segment()` and
upserts the result into `company_docs`.

Usage:
    PYTHONPATH=. python -m scripts.backfill_item_8_segment --symbols AAPL,MSFT,NVDA,GOOGL,META,AMZN,AVGO
    PYTHONPATH=. python -m scripts.backfill_item_8_segment --eligible-only --limit 200
    PYTHONPATH=. python -m scripts.backfill_item_8_segment --dry-run --symbols AAPL

Idempotent: skips symbols that already have an
ITEM_8_SEGMENT_INFORMATION row for the same accession_no.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone

# Load .env BEFORE app imports
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip("'").strip('"').split(" #")[0].strip())

from sqlalchemy import text

log = logging.getLogger("backfill_item_8_segment")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def _already_has_section(conn, symbol: str, accession_no: str | None) -> bool:
    sql = """
        SELECT 1 FROM company_docs
        WHERE symbol = :sym
          AND section = 'ITEM_8_SEGMENT_INFORMATION'
    """
    params: dict[str, object] = {"sym": symbol}
    if accession_no:
        sql += " AND metadata_json->>'accession_no' = :acc"
        params["acc"] = accession_no
    sql += " LIMIT 1"
    return bool(conn.execute(text(sql), params).fetchone())


def _list_targets(conn, eligible_only: bool, symbols: list[str] | None, limit: int) -> list[dict]:
    if symbols:
        syms = [s.strip().upper() for s in symbols if s.strip()]
        where = "AND cd.symbol = ANY(:syms)"
        params: dict = {"syms": syms}
    elif eligible_only:
        from app.engines.analysis_eligibility import get_analysis_eligible_symbols
        syms = list(get_analysis_eligible_symbols(region="us"))
        where = "AND cd.symbol = ANY(:syms)"
        params = {"syms": syms}
    else:
        where = ""
        params = {}

    # Phase H3 — relaxed: previously required `metadata_json ? 'object_store'`
    # because S3-cached HTML is faster. TSM and other 20-F filers don't
    # always have object_store populated; the per-row fetcher already
    # falls back to a fresh SEC re-fetch via source_url. Keep the
    # filter accepting either S3 OR a source_url, which covers all
    # 10-K + 20-F filings that have been seen by docloader.
    sql = f"""
        SELECT DISTINCT ON (cd.symbol)
            cd.symbol, cd.doc_type, cd.source_url,
            cd.published_at, cd.target_run_ts,
            cd.metadata_json
        FROM company_docs cd
        WHERE cd.doc_type IN ('10-K', '20-F')
          AND (cd.metadata_json ? 'object_store' OR cd.source_url IS NOT NULL)
          {where}
        ORDER BY cd.symbol, cd.published_at DESC NULLS LAST, cd.ingested_at DESC NULLS LAST
        LIMIT :lim
    """
    params["lim"] = limit
    rows = conn.execute(text(sql), params).fetchall()
    out: list[dict] = []
    for r in rows:
        md = r[5] if isinstance(r[5], dict) else json.loads(r[5] or "{}")
        store = md.get("object_store") or {}
        html_obj = store.get("html") or {}
        html_uri = html_obj.get("uri")
        out.append({
            "symbol": r[0],
            "doc_type": r[1],
            "source_url": r[2],
            "published_at": r[3],
            "target_run_ts": r[4],
            "html_uri": html_uri,
            "accession_no": md.get("accession_no"),
            "primary_document": md.get("primary_document"),
        })
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--eligible-only", action="store_true")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.db import get_engine
    from app.engines.sec_section_parser import (
        extract_item_8_segment,
        extract_item_18_segment_20f,
    )
    from app.engines.docloader import (
        insert_company_doc_zero_embedding,
        ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS,
        DOCLOADER_INGEST_VERSION,
    )
    from app.integrations import object_store

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()] if args.symbols else None
    eng = get_engine()

    with eng.connect() as conn:
        targets = _list_targets(conn, args.eligible_only, symbols, args.limit)
    log.info("found %d 10-K targets for Item 8 Segment Information backfill", len(targets))

    counts = {"inserted": 0, "missing": 0, "already_present": 0, "fetch_error": 0}

    for i, t in enumerate(targets, 1):
        sym = t["symbol"]
        accession = t.get("accession_no")

        with eng.connect() as conn:
            if _already_has_section(conn, sym, accession):
                counts["already_present"] += 1
                log.info("[%d/%d] %s: already present, skip", i, len(targets), sym)
                continue

        # Fetch raw HTML (S3 first, then SEC re-fetch)
        raw: str | None = None
        if t.get("html_uri"):
            try:
                raw = object_store.get_gzip_text(uri=t["html_uri"])
            except Exception as e:
                log.warning("[%d/%d] %s: S3 fetch failed (%s), trying SEC", i, len(targets), sym, e)
                raw = None
        if raw is None and t.get("source_url"):
            try:
                from app.engines.docloader import _sec_get_text
                raw = _sec_get_text(t["source_url"], timeout=60)
            except Exception as e:
                counts["fetch_error"] += 1
                log.warning("[%d/%d] %s: SEC re-fetch failed: %s", i, len(targets), sym, e)
                continue
        if raw is None:
            counts["fetch_error"] += 1
            log.warning("[%d/%d] %s: no HTML source available", i, len(targets), sym)
            continue

        # Phase H3 — route by filing form. 10-K → Item 8; 20-F → Item 18.
        doc_type = (t.get("doc_type") or "").upper()
        if doc_type == "20-F":
            section_text = extract_item_18_segment_20f(raw)
        else:
            section_text = extract_item_8_segment(raw)
        if not section_text:
            counts["missing"] += 1
            log.info("[%d/%d] %s: segment note not found in filing", i, len(targets), sym)
            continue

        if args.dry_run:
            log.info("[%d/%d] %s: [DRY] item_8_segment=%d chars", i, len(targets), sym, len(section_text))
            continue

        try:
            persist = section_text[:ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS]
            md = {
                "accession_no": accession,
                "primary_document": t.get("primary_document"),
                "used_url": t.get("source_url"),
                "ingest_version": DOCLOADER_INGEST_VERSION,
                "item_8_segment_source_chars": len(section_text),
                "backfill": True,
                "backfill_at": datetime.now(timezone.utc).isoformat(),
            }
            if len(section_text) > ITEM_8_SEGMENT_DB_CONTENT_MAX_CHARS:
                md["db_content_trimmed"] = True
            insert_company_doc_zero_embedding(
                symbol=sym,
                doc_type=t["doc_type"],
                title=f"{sym} 10-K {accession} Item 8 Segment Info (backfill)",
                source_url=t.get("source_url"),
                published_at=t.get("published_at"),
                content=persist,
                target_run_ts=t.get("target_run_ts"),
                section="ITEM_8_SEGMENT_INFORMATION",
                source="SEC",
                metadata_json=md,
                content_hash_text=persist,
            )
            counts["inserted"] += 1
            log.info("[%d/%d] %s: inserted Item 8 Segment Info (%d chars)", i, len(targets), sym, len(persist))
        except Exception as e:
            log.warning("[%d/%d] %s: insert failed: %s", i, len(targets), sym, e)

    log.info("backfill summary: %s", counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
