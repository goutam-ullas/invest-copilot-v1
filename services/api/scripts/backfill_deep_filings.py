#!/usr/bin/env python3
"""A1 — DEEP EDGAR history backfill (Cycle 2, Phase A critical path).

WHY: parsed Item 1A / Item 7 MD&A / Item 1 Business / 10-Q Item 2 sections in `company_docs`
only reach ~2025-07, which starved every LLM-analyst test (F1/F1') of historical evidence and
capped the backtest horizon at 210d. ROOT CAUSE is tooling, not data: the live loader
(`docloader._fetch_recent_filings`) reads only `filings.recent` AND breaks at
MAX_FILINGS_PER_SYMBOL=2. SEC EDGAR retains every historical 10-K/10-Q/20-F for free.

WHAT: for each symbol, walk the FULL submissions record via `docloader._fetch_all_filings`
(recent + paginated `filings.files[]` shards), drop accessions already ingested, and hand the
remainder to `docloader.force_ingest_symbol(filings_override=...)` — which reuses the existing,
unchanged section-writing pipeline (`sec_section_parser.extract_item_1a/7/1/2_mda_10q`) and
writes the SAME section labels, so `alpha_phase_a.raw_evidence` picks them up with zero
downstream change.

PIT SAFETY: `published_at` is stamped from the SEC filingDate by the existing pipeline, never
the crawl date, so extending coverage is inherently leak-safe (evidence readers already filter
`published_at <= anchor`).

Gated by DEEP_EDGAR_BACKFILL_ENABLED=1. Resumable (accession dedupe). SEC-fair-access paced.

  # pilot slice first (validate the walker, then run Phase B)
  DEEP_EDGAR_BACKFILL_ENABLED=1 PYTHONPATH=. python scripts/backfill_deep_filings.py \
      --pool=easy_games --since=2015-01-01 --limit=50 --dry-run
  # then for real, then the full universe
  DEEP_EDGAR_BACKFILL_ENABLED=1 PYTHONPATH=. python scripts/backfill_deep_filings.py \
      --pool=easy_games --since=2015-01-01
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:  # load .env before app imports (matches sibling scripts)
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

log = logging.getLogger("backfill_deep_filings")


#: the narrative sections this backfill exists to populate
TARGET_SECTIONS = ["ITEM_1A_RISK_FACTORS", "ITEM_7_MDA", "ITEM_2_MDA_10Q", "ITEM_1_BUSINESS"]


def _accessions_with_sections(conn, symbol: str) -> set[str]:
    """Accessions that ALREADY have parsed narrative sections for this symbol.

    CRITICAL: do NOT reuse `docloader._get_ingested_accessions_for_symbol` here — it unions
    `company_docs` with `company_facts`, and the deep XBRL backfill put ~60-70 historical
    accessions per symbol into `company_facts`. Those filings have NO parsed Item 1A/MD&A rows
    (measured: COHR 66 fact-accessions vs 3 with sections; ILMN 65 vs 0), so the strict filter
    marks them "done" and this backfill silently no-ops on exactly the history we need.
    """
    from sqlalchemy import text
    rows = conn.execute(text(
        """
        SELECT DISTINCT UPPER(TRIM(COALESCE(metadata_json->>'accession_no',''))) AS accn
        FROM company_docs
        WHERE UPPER(TRIM(symbol)) = :sym
          AND section = ANY(:secs)
          AND COALESCE(metadata_json->>'accession_no','') <> ''
        """
    ), {"sym": symbol.upper().strip(), "secs": TARGET_SECTIONS}).fetchall()
    return {str(r[0]).upper().strip() for r in rows if r[0]}


def _universe(pool: str, limit: int | None) -> list[str]:
    """Symbol list. 'easy_games' = the backtest pool (under-covered mid-cap, has filings);
    'docs' = every symbol already having any company_docs row (the ~1,983 full crawl)."""
    from app.db import get_engine
    from sqlalchemy import text
    eng = get_engine()
    with eng.connect() as conn:
        if pool == "easy_games":
            from app.evals import easy_games_universe as eg
            # union across recent anchors so the pool is stable, not anchor-specific
            syms: list[str] = []
            seen = set()
            for a in ("2025-09-02", "2025-12-01"):
                try:
                    for s in eg.cohort(conn, a, pool="easy_games", source="docs", max_names=400):
                        if s not in seen:
                            seen.add(s)
                            syms.append(s)
                except Exception as e:
                    log.warning("cohort(%s) failed: %s", a, e)
            out = syms
        else:
            rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM company_docs WHERE symbol IS NOT NULL ORDER BY symbol"
            )).fetchall()
            out = [str(r[0]).upper() for r in rows if r[0]]
    return out[:limit] if limit else out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default="easy_games", choices=("easy_games", "docs"))
    ap.add_argument("--symbols", default="", help="explicit comma-separated list (overrides --pool)")
    ap.add_argument("--since", default="2015-01-01", help="only filings filed on/after this date")
    ap.add_argument("--forms", default="", help="comma-separated form filter, e.g. '10-K' (default: "
                                                "docloader FORM_TYPES). 10-K carries Item 1A + Item 7 MD&A "
                                                "+ Item 1 Business, so it is the highest-value-per-fetch pass.")
    ap.add_argument("--limit", type=int, default=None, help="cap number of symbols")
    ap.add_argument("--max-per-symbol", type=int, default=None, help="cap filings per symbol")
    ap.add_argument("--sleep", type=float, default=0.5, help="extra pause between symbols (SEC fair access)")
    ap.add_argument("--dedupe", default="sections", choices=("sections", "strict"),
                    help="'sections' (default): re-ingest filings lacking parsed ITEM_* rows. "
                         "'strict': legacy docs+facts accession filter (silently skips ~all history)")
    ap.add_argument("--dry-run", action="store_true", help="report what WOULD be ingested; no writes")
    ap.add_argument("--progress", default="/tmp/deep_filings.sum")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    from app.engines import docloader as dl

    if not dl.DEEP_EDGAR_BACKFILL_ENABLED and not args.dry_run:
        log.error("DEEP_EDGAR_BACKFILL_ENABLED is not set — refusing to run (use --dry-run to preview).")
        return 2

    since = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    max_per = args.max_per_symbol or dl.DEEP_EDGAR_MAX_FILINGS_PER_SYMBOL

    if args.symbols.strip():
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = _universe(args.pool, args.limit)
    log.info("deep backfill: %d symbols, since=%s, max_per_symbol=%d, dry_run=%s",
             len(symbols), args.since, max_per, args.dry_run)

    totals = {"symbols": 0, "candidate_filings": 0, "new_filings": 0, "ingested": 0,
              "sections_written": 0, "errors": 0, "sec_blocked": 0}

    form_filter = {f.strip().upper() for f in args.forms.split(",") if f.strip()} or None
    if form_filter:
        log.info("form filter: %s", sorted(form_filter))

    for i, sym in enumerate(symbols, 1):
        try:
            deep = dl._fetch_all_filings(sym, since=since, max_total=max_per, forms=form_filter)
        except dl.SecBlockedError as e:
            log.warning("[%d/%d] %s SEC cooldown: %s — stopping", i, len(symbols), sym, e)
            totals["sec_blocked"] += 1
            break
        except Exception as e:
            log.warning("[%d/%d] %s submissions failed: %s", i, len(symbols), sym, e)
            totals["errors"] += 1
            continue

        totals["symbols"] += 1
        totals["candidate_filings"] += len(deep)
        try:
            if args.dedupe == "strict":
                already = dl._get_ingested_accessions_for_symbol(sym)
            else:
                from app.db import get_engine
                with get_engine().connect() as _c:
                    already = _accessions_with_sections(_c, sym)
        except Exception as e:
            log.warning("%s dedupe failed (%s) — treating as none ingested", sym, e)
            already = set()
        fresh = [f for f in deep if f.accession_no.upper().strip() not in already]
        totals["new_filings"] += len(fresh)

        if not fresh:
            log.info("[%d/%d] %s: %d filings, 0 new (already ingested)", i, len(symbols), sym, len(deep))
            continue
        if args.dry_run:
            oldest = min((f.filed_at for f in fresh if f.filed_at), default=None)
            log.info("[%d/%d] %s: %d deep / %d NEW (oldest new %s) [dry-run]",
                     i, len(symbols), sym, len(deep), len(fresh),
                     oldest.date().isoformat() if oldest else "?")
            continue

        try:
            res = dl.force_ingest_symbol(sym, filings_override=fresh,
                                         max_filings_per_form=len(fresh) or 1)
        except Exception as e:
            log.warning("[%d/%d] %s ingest failed: %s", i, len(symbols), sym, e)
            totals["errors"] += 1
            continue

        if not res.get("ok"):
            log.warning("[%d/%d] %s ingest not ok: %s", i, len(symbols), sym, res.get("error"))
            totals["errors"] += 1
        else:
            fl = res.get("filings") or []
            wrote = sum(1 for f in fl if f.get("status") not in ("fetch_failed", "sec_blocked"))
            secs = sum(len(f.get("sections") or {}) for f in fl)
            totals["ingested"] += wrote
            totals["sections_written"] += secs
            log.info("[%d/%d] %s: %d new -> %d ingested, %d section rows",
                     i, len(symbols), sym, len(fresh), wrote, secs)

        try:
            with open(args.progress, "w") as fh:
                fh.write(json.dumps(totals) + f"\nlast_symbol={sym} ({i}/{len(symbols)})\n")
        except Exception:
            pass
        if args.sleep:
            time.sleep(args.sleep)

    log.info("DONE %s", json.dumps(totals))
    print(json.dumps(totals, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
