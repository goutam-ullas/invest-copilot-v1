"""Ingest 20-F filings for foreign private issuers (TSM, BABA, BIDU, etc.).

These ADRs have CIKs registered in SEC EDGAR but they're typically not
in the docloader's discovery shortlist. This script targets a list of
symbols, calls _fetch_recent_filings() directly, picks the latest 20-F,
fetches the HTML, runs the form-aware section extractors, and inserts
both the FILING row and the three section rows
(ITEM_1A_RISK_FACTORS / ITEM_7_MDA / ITEM_1_BUSINESS).

Cost: SEC fetch only (free). ~5-15s per symbol (HTMLs are 5-10MB).
Idempotent — relies on doc_hash + accession_no upsert behavior.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

import requests

from app.engines.docloader import (
    _fetch_recent_filings,
    _build_filing_url,
    insert_company_doc_zero_embedding,
    extract_text_from_html,
    ITEM_1A_DB_CONTENT_MAX_CHARS,
    ITEM_7_DB_CONTENT_MAX_CHARS,
    ITEM_1_DB_CONTENT_MAX_CHARS,
)
from app.engines.sec_section_parser import (
    extract_item_3d_risk_factors_20f,
    extract_item_5_mda_20f,
    extract_item_4_business_20f,
)

logging.basicConfig(level=logging.WARNING, format="%(message)s")
log = logging.getLogger("ingest_20f")

HEADERS = {
    "User-Agent": "DawoResearch/1.0 (contact@example.com)",
    "Accept": "text/html",
    "Accept-Encoding": "gzip, deflate",
}


def fetch_html(url: str) -> str | None:
    try:
        r = requests.get(url, headers=HEADERS, timeout=60)
    except Exception as e:
        log.warning("fetch error %s: %s", url, e)
        return None
    if r.status_code != 200:
        log.warning("fetch %s status=%s", url, r.status_code)
        return None
    return r.text


def ingest_symbol(sym: str) -> dict:
    """Ingest the latest 20-F for one symbol. Returns summary dict."""
    out: dict = {"symbol": sym, "ok": False}
    try:
        filings = _fetch_recent_filings(sym)
    except Exception as e:
        out["reason"] = f"fetch_filings_error:{e}"
        return out
    candidates = [f for f in filings if f.form == "20-F"]
    if not candidates:
        out["reason"] = "no_20f_in_recent"
        return out
    f = candidates[0]
    url = _build_filing_url(sym, f.accession_no, f.primary_document)
    if not url:
        out["reason"] = "could_not_build_url"
        return out
    out["url"] = url
    out["accession"] = f.accession_no
    out["filed_at"] = str(f.filed_at)

    html = fetch_html(url)
    if not html:
        out["reason"] = "fetch_failed"
        return out
    out["html_bytes"] = len(html)

    # Insert FILING row first (text content, capped at the global FILING cap).
    filing_text = extract_text_from_html(html)
    md = {
        "accession_no": f.accession_no,
        "primary_document": f.primary_document,
        "used_url": url,
        "ingested_by": "ingest_20f",
    }
    target_run_ts = f.filed_at or datetime.now(timezone.utc)
    insert_company_doc_zero_embedding(
        symbol=sym,
        doc_type=f.form,
        title=f"{sym} {f.form} {f.accession_no}",
        source_url=url,
        published_at=f.filed_at,
        content=filing_text,
        target_run_ts=target_run_ts,
        section="FILING",
        source="SEC",
        metadata_json=md,
        content_hash_text=filing_text,
    )

    # Section rows.
    sections_inserted = 0
    for parser_fn, section_name, cap in (
        (extract_item_3d_risk_factors_20f, "ITEM_1A_RISK_FACTORS",
         ITEM_1A_DB_CONTENT_MAX_CHARS),
        (extract_item_5_mda_20f, "ITEM_7_MDA",
         ITEM_7_DB_CONTENT_MAX_CHARS),
        (extract_item_4_business_20f, "ITEM_1_BUSINESS",
         ITEM_1_DB_CONTENT_MAX_CHARS),
    ):
        try:
            section_text = parser_fn(html)
        except Exception as e:
            log.warning("%s %s parser error: %s", sym, section_name, e)
            section_text = None
        if not section_text:
            continue
        try:
            insert_company_doc_zero_embedding(
                symbol=sym,
                doc_type=f.form,
                title=f"{sym} {f.form} {f.accession_no} {section_name}",
                source_url=url,
                published_at=f.filed_at,
                content=section_text,
                target_run_ts=target_run_ts,
                section=section_name,
                source="SEC",
                metadata_json={**md, f"{section_name.lower()}_source_chars": len(section_text)},
                content_hash_text=section_text[:cap],
                max_chars=cap,
            )
            sections_inserted += 1
        except Exception as e:
            log.warning("%s %s insert error: %s", sym, section_name, e)

    out["ok"] = True
    out["sections_inserted"] = sections_inserted
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", type=str, required=True,
                        help="Comma-separated symbols (ADRs that file 20-F).")
    parser.add_argument("--sleep", type=float, default=0.5)
    args = parser.parse_args()

    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    print(f"Ingesting 20-Fs for {len(syms)} symbols")
    summary = {"total": len(syms), "ok": 0, "no_20f": 0, "fetch_failed": 0, "errors": 0}
    for i, sym in enumerate(syms, 1):
        print(f"[{i}/{len(syms)}] {sym} ...", end=" ", flush=True)
        r = ingest_symbol(sym)
        if r.get("ok"):
            summary["ok"] += 1
            print(f"OK accession={r.get('accession')} sections={r.get('sections_inserted')}/3 html={r.get('html_bytes')}")
        else:
            reason = r.get("reason", "?")
            if reason == "no_20f_in_recent":
                summary["no_20f"] += 1
            elif reason in ("fetch_failed", "could_not_build_url"):
                summary["fetch_failed"] += 1
            else:
                summary["errors"] += 1
            print(f"FAILED reason={reason}")
        time.sleep(args.sleep)

    print()
    print(f"=== Ingest summary ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
