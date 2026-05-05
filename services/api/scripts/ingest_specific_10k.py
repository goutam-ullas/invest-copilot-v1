"""One-off: ingest the most-recent 10-K filing for specific symbols.

Used to backfill `company_docs` for symbols missed by the production
docloader run (e.g. JNJ + JPM, where the discovery shortlist did not
include them and the read paths in `risk_factors_engine.extract_risks`
and `opportunities_engine.extract_opportunities` graceful-degrade as
a result).

Mirrors the four-row pattern from `docloader.run_doc_loader_latest`:

    company_docs(doc_type='10-K', section='FILING')
    company_docs(doc_type='10-K', section='ITEM_1A_RISK_FACTORS')
    company_docs(doc_type='10-K', section='ITEM_7_MDA')
    company_docs(doc_type='10-K', section='ITEM_1_BUSINESS')

Idempotent — `insert_company_doc_zero_embedding` writes through
`ON CONFLICT (doc_hash) DO NOTHING`.

Usage (from services/api with venv activated):
    PYTHONPATH=. python -m scripts.ingest_specific_10k --symbols JNJ,JPM
    PYTHONPATH=. python -m scripts.ingest_specific_10k --symbols JNJ --dry-run
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone

# Load .env BEFORE app imports (matches backfill_item_1a pattern).
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip("'").strip('"').split(" #")[0].strip())

log = logging.getLogger("ingest_specific_10k")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


def _safe_published_at(filed: str | None) -> datetime | None:
    if not filed:
        return None
    try:
        return datetime.fromisoformat(filed).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _ingest_one(sym: str, *, dry_run: bool) -> dict:
    from app.integrations import sec_gov
    from app.engines.sec_section_parser import (
        extract_item_1a, extract_item_7, extract_item_1,
    )
    from app.engines.docloader import (
        insert_company_doc_zero_embedding,
        extract_text_from_html,
        ITEM_1A_DB_CONTENT_MAX_CHARS,
        ITEM_7_DB_CONTENT_MAX_CHARS,
        ITEM_1_DB_CONTENT_MAX_CHARS,
        DOCLOADER_INGEST_VERSION,
    )

    out = {"symbol": sym, "filing": None, "item_1a": None, "item_7": None, "item_1": None}

    filings = sec_gov.fetch_recent_filings_us(sym, ["10-K"], max_n=1)
    if not filings:
        log.warning("%s: no 10-K filing found in SEC submissions", sym)
        out["error"] = "no_10k_in_submissions"
        return out

    f = filings[0]
    url = f["linkToHtml"]
    log.info("%s: fetching %s (filed %s)", sym, url, f["filedAt"])

    html = sec_gov.download_filing_html(url)
    log.info("%s: downloaded %d chars of HTML", sym, len(html))

    content = extract_text_from_html(html)
    log.info("%s: prose length %d chars", sym, len(content))

    item_1a = extract_item_1a(html)
    item_7 = extract_item_7(html)
    item_1 = extract_item_1(html)
    log.info(
        "%s: parsed sections — item_1a=%s item_7=%s item_1=%s",
        sym,
        len(item_1a) if item_1a else 0,
        len(item_7) if item_7 else 0,
        len(item_1) if item_1 else 0,
    )

    accession_no = url.rsplit("/", 2)[-2]  # "000020040626000016"
    primary_document = url.rsplit("/", 1)[-1]
    published_at = _safe_published_at(f.get("filedAt"))
    target_run_ts = datetime.now(timezone.utc)

    base_md = {
        "accession_no": accession_no,
        "primary_document": primary_document,
        "used_url": url,
        "ingest_version": DOCLOADER_INGEST_VERSION,
        "manual_ingest": True,
        "ingested_by": "scripts.ingest_specific_10k",
    }

    if dry_run:
        log.info("%s: [DRY] would insert FILING + 3 sections", sym)
        out["filing"] = "dry_run"
        return out

    # 1. FILING (full prose)
    inserted, status = insert_company_doc_zero_embedding(
        symbol=sym,
        doc_type="10-K",
        title=f"{sym} 10-K {accession_no}",
        source_url=url,
        published_at=published_at,
        content=content,
        target_run_ts=target_run_ts,
        section="FILING",
        source="SEC",
        metadata_json=dict(base_md),
        content_hash_text=content,
    )
    out["filing"] = status
    log.info("%s: FILING insert → %s", sym, status)

    # 2. ITEM_1A_RISK_FACTORS
    if item_1a:
        persist = item_1a[:ITEM_1A_DB_CONTENT_MAX_CHARS]
        md = dict(base_md)
        md["item_1a_source_chars"] = len(item_1a)
        if len(item_1a) > ITEM_1A_DB_CONTENT_MAX_CHARS:
            md["db_content_trimmed"] = True
        _, status = insert_company_doc_zero_embedding(
            symbol=sym,
            doc_type="10-K",
            title=f"{sym} 10-K {accession_no} Item 1A",
            source_url=url,
            published_at=published_at,
            content=persist,
            target_run_ts=target_run_ts,
            section="ITEM_1A_RISK_FACTORS",
            source="SEC",
            metadata_json=md,
            content_hash_text=persist,
        )
        out["item_1a"] = status
        log.info("%s: ITEM_1A_RISK_FACTORS insert → %s (%d chars)", sym, status, len(persist))

    # 3. ITEM_7_MDA
    if item_7:
        persist = item_7[:ITEM_7_DB_CONTENT_MAX_CHARS]
        md = dict(base_md)
        md["item_7_source_chars"] = len(item_7)
        if len(item_7) > ITEM_7_DB_CONTENT_MAX_CHARS:
            md["db_content_trimmed"] = True
        _, status = insert_company_doc_zero_embedding(
            symbol=sym,
            doc_type="10-K",
            title=f"{sym} 10-K {accession_no} Item 7 MD&A",
            source_url=url,
            published_at=published_at,
            content=persist,
            target_run_ts=target_run_ts,
            section="ITEM_7_MDA",
            source="SEC",
            metadata_json=md,
            content_hash_text=persist,
        )
        out["item_7"] = status
        log.info("%s: ITEM_7_MDA insert → %s (%d chars)", sym, status, len(persist))

    # 4. ITEM_1_BUSINESS
    if item_1:
        persist = item_1[:ITEM_1_DB_CONTENT_MAX_CHARS]
        md = dict(base_md)
        md["item_1_source_chars"] = len(item_1)
        if len(item_1) > ITEM_1_DB_CONTENT_MAX_CHARS:
            md["db_content_trimmed"] = True
        _, status = insert_company_doc_zero_embedding(
            symbol=sym,
            doc_type="10-K",
            title=f"{sym} 10-K {accession_no} Item 1 Business",
            source_url=url,
            published_at=published_at,
            content=persist,
            target_run_ts=target_run_ts,
            section="ITEM_1_BUSINESS",
            source="SEC",
            metadata_json=md,
            content_hash_text=persist,
        )
        out["item_1"] = status
        log.info("%s: ITEM_1_BUSINESS insert → %s (%d chars)", sym, status, len(persist))

    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="JNJ,JPM",
                        help="Comma-separated list of tickers (default: JNJ,JPM)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Fetch + parse + report, but do not write to DB")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    log.info("ingesting %d symbols: %s (dry_run=%s)", len(symbols), symbols, args.dry_run)

    summary: list[dict] = []
    for sym in symbols:
        try:
            summary.append(_ingest_one(sym, dry_run=args.dry_run))
        except Exception as e:
            log.exception("%s: ingest failed: %s", sym, e)
            summary.append({"symbol": sym, "error": str(e)})

    log.info("ingest summary: %s", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
