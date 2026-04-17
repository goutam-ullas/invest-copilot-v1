"""One-off backfill: extract Item 1A from existing 10-K filings.

Reads `company_docs` for 10-K rows that have `metadata_json.object_store.html.uri`
(Fly S3), downloads the gzipped HTML, parses Item 1A via
`sec_section_parser.extract_item_1a`, and inserts a second
`company_docs` row with `section='ITEM_1A_RISK_FACTORS'`.

After this lands, `run_risk_factors_refresh()` will have Item 1A rows
to extract structured risks from.

Usage (from services/api with venv activated):
    PYTHONPATH=. python -m scripts.backfill_item_1a --eligible-only --limit 100
    PYTHONPATH=. python -m scripts.backfill_item_1a --symbols AAPL,MSFT,UBER

Flags:
    --eligible-only     Only process symbols in the analysis-eligibility universe.
    --limit N           Max symbols to process (default 120).
    --symbols A,B,C     Process this exact list, overriding --eligible-only.
    --dry-run           Parse + report, but do NOT insert rows.

The script is idempotent: it skips symbols that already have an
ITEM_1A_RISK_FACTORS row for the same accession_no.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone

# Load .env BEFORE app imports (same pattern as ab_test_lead_analyst).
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

log = logging.getLogger("backfill_item_1a")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def _already_has_item_1a(conn, symbol: str, accession_no: str | None) -> bool:
    """Check if this (symbol, accession) already has an ITEM_1A row.
    When accession is None we check just the symbol — idempotency is
    weaker but avoids duplicating Item 1A for the same symbol."""
    sql = """
        SELECT 1 FROM company_docs
        WHERE symbol = :sym
          AND section = 'ITEM_1A_RISK_FACTORS'
    """
    params: dict[str, object] = {"sym": symbol}
    if accession_no:
        sql += " AND metadata_json->>'accession_no' = :acc"
        params["acc"] = accession_no
    sql += " LIMIT 1"
    row = conn.execute(text(sql), params).fetchone()
    return bool(row)


def _list_backfill_targets(
    conn,
    eligible_only: bool,
    symbols: list[str] | None,
    limit: int,
) -> list[dict]:
    """Return the list of 10-K rows to process.

    Prefers each symbol's most recent 10-K with an object-store URI.
    """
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

    sql = f"""
        SELECT DISTINCT ON (cd.symbol)
            cd.symbol, cd.doc_type, cd.source_url,
            cd.published_at, cd.target_run_ts,
            cd.metadata_json
        FROM company_docs cd
        WHERE cd.doc_type = '10-K'
          AND cd.metadata_json ? 'object_store'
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
        # Prefer raw HTML (preserves section headers for the parser).
        # Text-only archives from legacy docloader had their headers
        # stripped by the prose filter — parser can't find "Item 1A."
        # Fall back order: S3 html → SEC re-fetch (via source_url).
        # Deliberately DO NOT use the text-only S3 copy: it's
        # header-less and the Item 1A parser returns None on it.
        html_obj = store.get("html") or {}
        html_uri = html_obj.get("uri")
        out.append({
            "symbol": r[0],
            "doc_type": r[1],
            "source_url": r[2],
            "published_at": r[3],
            "target_run_ts": r[4],
            "html_uri": html_uri,  # None if not in S3
            "accession_no": md.get("accession_no"),
            "primary_document": md.get("primary_document"),
        })
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=120)
    parser.add_argument("--eligible-only", action="store_true")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.db import get_engine
    from app.engines.sec_section_parser import extract_item_1a
    from app.engines.docloader import (
        insert_company_doc_zero_embedding,
        ITEM_1A_DB_CONTENT_MAX_CHARS,
        DOCLOADER_INGEST_VERSION,
    )
    from app.integrations import object_store

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()] if args.symbols else None
    eng = get_engine()

    with eng.connect() as conn:
        targets = _list_backfill_targets(
            conn,
            eligible_only=args.eligible_only,
            symbols=symbols,
            limit=args.limit,
        )
    log.info("found %d 10-K targets for Item 1A backfill", len(targets))

    counts = {
        "parsed": 0,
        "inserted": 0,
        "too_short": 0,
        "no_item_1a": 0,
        "already_present": 0,
        "fetch_error": 0,
    }

    for i, t in enumerate(targets, 1):
        sym = t["symbol"]
        accession = t.get("accession_no")

        # Idempotency check
        with eng.connect() as conn:
            if _already_has_item_1a(conn, sym, accession):
                counts["already_present"] += 1
                log.info("[%d/%d] %s: already has Item 1A row (accession=%s), skip",
                         i, len(targets), sym, accession)
                continue

        # Fetch raw HTML: prefer S3 archive, fall back to re-fetching
        # directly from SEC (source_url) for filings whose S3 copy is
        # text-only (legacy docloader) or missing entirely.
        raw: str | None = None
        if t.get("html_uri"):
            try:
                raw = object_store.get_gzip_text(uri=t["html_uri"])
            except Exception as e:
                log.warning("[%d/%d] %s: S3 html fetch failed (%s), trying SEC", i, len(targets), sym, e)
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

        # Parse Item 1A
        item_1a = extract_item_1a(raw)
        if not item_1a:
            counts["no_item_1a"] += 1
            log.info("[%d/%d] %s: no Item 1A extracted (filing %s)",
                     i, len(targets), sym, accession)
            continue
        counts["parsed"] += 1

        if len(item_1a) < 2000:
            counts["too_short"] += 1
            log.info("[%d/%d] %s: Item 1A too short (%d chars)",
                     i, len(targets), sym, len(item_1a))
            continue

        if args.dry_run:
            log.info("[%d/%d] %s: [DRY] would insert Item 1A (%d chars)",
                     i, len(targets), sym, len(item_1a))
            continue

        # Insert the ITEM_1A_RISK_FACTORS row
        try:
            persist = item_1a[:ITEM_1A_DB_CONTENT_MAX_CHARS]
            md = {
                "accession_no": accession,
                "primary_document": t.get("primary_document"),
                "used_url": t.get("source_url"),
                "ingest_version": DOCLOADER_INGEST_VERSION,
                "item_1a_source_chars": len(item_1a),
                "backfill": True,
                "backfill_at": datetime.now(timezone.utc).isoformat(),
            }
            if len(item_1a) > ITEM_1A_DB_CONTENT_MAX_CHARS:
                md["db_content_trimmed"] = True
            insert_company_doc_zero_embedding(
                symbol=sym,
                doc_type=t["doc_type"],
                title=f"{sym} 10-K {accession} Item 1A (backfill)",
                source_url=t.get("source_url"),
                published_at=t.get("published_at"),
                content=persist,
                target_run_ts=t.get("target_run_ts"),
                section="ITEM_1A_RISK_FACTORS",
                source="SEC",
                metadata_json=md,
                content_hash_text=persist,
            )
            counts["inserted"] += 1
            log.info("[%d/%d] %s: inserted Item 1A (%d chars)",
                     i, len(targets), sym, len(persist))
        except Exception as e:
            log.warning("[%d/%d] %s: insert failed: %s", i, len(targets), sym, e)

    log.info("backfill summary: %s", counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
