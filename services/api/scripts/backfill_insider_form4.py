"""Deep SEC Form-4 (insider-transaction) backfill for the insider pod (`app/evals/insider_pod.py`).

`insider_transactions` is empty in prod — the refresh job only ever read the submissions `filings.recent` block
(a few years for active filers). This script deepens it: for each symbol it pages BOTH `filings.recent` AND the
older paginated `filings.files` submission pages, parses every Form 4 XML, and upserts the transactions
(electronic Form 4 has been mandatory since June 2003 -> history to ~2003). PIT-safe: each row carries its true
transaction_date + filed_at.

COST: one HTTP GET per Form-4 accession at SEC's ~10 req/s rate limit -> the FULL universe is HOURS. Use
--symbols for a bounded run; --limit caps names. NEVER trades or moves money — data ingestion only.

    python scripts/backfill_insider_form4.py --symbols AAPL,MSFT        # a few names (verify the path)
    python scripts/backfill_insider_form4.py --limit 500                # the rated universe (hours)
"""
from __future__ import annotations

import argparse
import os
import time

import requests


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def _all_form4_refs(ie, cik: str, since: str) -> list[tuple]:
    """(accession_nodash, primary_doc, filed) for every Form 4 with filed >= `since`, across recent + the older
    paginated submission files."""
    refs: list[tuple] = []

    def _harvest(block: dict) -> None:
        forms = block.get("form", []); accs = block.get("accessionNumber", [])
        docs = block.get("primaryDocument", []); dates = block.get("filingDate", [])
        for form, acc, doc, filed in zip(forms, accs, docs, dates):
            if form == "4" and filed >= since:
                refs.append((acc.replace("-", ""), doc, filed))

    data = ie._fetch_submission_json(cik)
    _harvest(data.get("filings", {}).get("recent", {}))
    for f in data.get("filings", {}).get("files", []):
        name = f.get("name")
        # older pages only matter if their date range can reach `since`
        if not name or (f.get("filingListDateTo") and f["filingListDateTo"] < since):
            continue
        try:
            time.sleep(0.12)
            r = requests.get(f"https://data.sec.gov/submissions/{name}", headers=ie._DATA_HEADERS, timeout=30)
            r.raise_for_status()
            _harvest(r.json())
        except Exception:
            continue
    return refs


def _backfill_symbol(ie, conn, symbol: str, since: str) -> int:
    from sqlalchemy import text
    cik = ie._get_cik(symbol)
    if not cik:
        return 0
    refs = _all_form4_refs(ie, cik, since)
    txns = []
    for acc_nodash, doc, filed in refs:
        try:
            xml = ie._fetch_form4_xml(cik, acc_nodash, doc)
        except Exception:
            continue
        for t in ie._parse_form4_xml(xml):
            t.update({"symbol": symbol, "cik": cik, "filed_at": filed,
                      "accession_number": acc_nodash, "form_type": "4"})
            txns.append(t)
    if txns:
        try:
            ie._upsert_transactions(conn, txns)
            conn.commit()
        except Exception:
            conn.rollback()
    return len(txns)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None, help="comma-separated (else the rated universe)")
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--since", default="2003-01-01")
    ap.add_argument("--skip-covered", action="store_true",
                    help="RESUMABLE: skip symbols already deep (>=5 txns with transaction_date <= since+400d). "
                         "Makes re-invocations monotonic — safe to re-kick after a kill without redundant fetches.")
    args = ap.parse_args()
    _ensure_env()
    from app.engines import insider_engine as ie
    from app.db import get_engine
    from sqlalchemy import text
    from datetime import date, timedelta

    with get_engine().connect() as conn:
        if args.symbols:
            syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        else:
            syms = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT symbol FROM sell_side_ratings LIMIT :n"), {"n": args.limit}).fetchall()]
        if args.skip_covered:
            cutoff = (date.fromisoformat(args.since) + timedelta(days=400)).isoformat()
            covered = {r[0] for r in conn.execute(text(
                "SELECT symbol FROM insider_transactions WHERE transaction_date <= :c "
                "GROUP BY symbol HAVING count(*) >= 5"), {"c": cutoff}).fetchall()}
            before = len(syms)
            syms = [s for s in syms if s not in covered]
            print(f"skip-covered: {before - len(syms)} already deep, {len(syms)} remaining", flush=True)
        print(f"backfilling Form 4 for {len(syms)} symbols since {args.since}", flush=True)
        total = 0
        for i, sym in enumerate(syms):
            n = _backfill_symbol(ie, conn, sym, args.since)
            total += n
            print(f"  [{i+1}/{len(syms)}] {sym}: {n} txns (cum {total})", flush=True)
        print(f"DONE total_txns={total}", flush=True)


if __name__ == "__main__":
    main()
