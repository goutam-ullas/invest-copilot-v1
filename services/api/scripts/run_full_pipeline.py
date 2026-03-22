"""
Full pipeline runner: repopulate data for top 500 stocks with new structured LLM schema.

Usage:
    cd services/api
    source .venv/bin/activate
    PYTHONPATH=. python scripts/run_full_pipeline.py [--phase PHASE] [--top-n N]

Phases (run in order, or specify one):
    1. screener     - Refresh stock universe (top 500)
    2. docloader    - Ingest SEC filings for top stocks
    3. signals      - Consensus + forensic + insider engines
    4. analyst      - LLM analysis with new structured schema (bull/bear, scenarios, monitoring)

Each phase can be run independently. The analyst phase is the most expensive (LLM API calls).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time

# Ensure app is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("pipeline")


def load_env():
    """Load .env from services/.env if DATABASE_URL not already set."""
    env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", ".env")
    if os.path.exists(env_path):
        log.info("Loading env from %s", env_path)
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip("'\"")
                    if key not in os.environ:
                        os.environ[key] = value
    # Set DATABASE_URL from NEON_CONN_STR if not set
    if not os.environ.get("DATABASE_URL") and os.environ.get("NEON_CONN_STR"):
        os.environ["DATABASE_URL"] = os.environ["NEON_CONN_STR"]
        log.info("Set DATABASE_URL from NEON_CONN_STR")


def run_screener(top_n: int = 500):
    """Phase 1: Refresh screener universe."""
    log.info("=" * 60)
    log.info("PHASE 1: SCREENER (top_n=%d)", top_n)
    log.info("=" * 60)
    from app.engines.screener import run_hybrid_screener_configurable
    t0 = time.time()
    result = run_hybrid_screener_configurable(top_k=top_n, region="us")
    elapsed = time.time() - t0
    log.info("Screener done in %.1fs: %s", elapsed, {k: v for k, v in result.items() if k != "results"})
    return result


def run_docloader(top_n: int = 500):
    """Phase 2: Ingest SEC filings for top stocks."""
    log.info("=" * 60)
    log.info("PHASE 2: DOCLOADER (top_n=%d)", top_n)
    log.info("=" * 60)
    # Override DOCLOADER_TOP_N for this run
    os.environ["DOCLOADER_TOP_N"] = str(top_n)
    from app.engines.docloader import run_doc_loader_latest
    t0 = time.time()
    result = run_doc_loader_latest(limit=top_n, region="us")
    elapsed = time.time() - t0
    log.info("Docloader done in %.1fs: ok=%s, symbols=%s",
             elapsed, result.get("ok"), result.get("symbols_processed"))
    return result


def run_signals(top_n: int = 500):
    """Phase 3: Run consensus, forensic, and insider engines."""
    log.info("=" * 60)
    log.info("PHASE 3: SIGNAL ENGINES (top_n=%d)", top_n)
    log.info("=" * 60)

    # Get top symbols from screener
    from app.db import get_engine
    from sqlalchemy import text
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT symbol FROM screen_results ORDER BY rank ASC LIMIT :n"
        ), {"n": top_n}).fetchall()
    symbols = [r[0] for r in rows]
    log.info("Got %d symbols from screener", len(symbols))

    results = {}

    # Consensus
    log.info("--- Consensus Engine ---")
    t0 = time.time()
    try:
        from app.engines.consensus_engine import run_consensus_refresh
        r = run_consensus_refresh(symbols=symbols[:top_n], region="us")
        results["consensus"] = r
        log.info("Consensus done in %.1fs: %s", time.time() - t0, r)
    except Exception as e:
        log.error("Consensus failed: %s", e)
        results["consensus"] = {"ok": False, "error": str(e)}

    # Forensic signals
    log.info("--- Forensic Signals ---")
    t0 = time.time()
    try:
        from app.engines.forensic_signals import run_forensic_signals
        r = run_forensic_signals(symbols=symbols[:top_n], region="us")
        results["forensic"] = r
        log.info("Forensic done in %.1fs: %s", time.time() - t0, r)
    except Exception as e:
        log.error("Forensic failed: %s", e)
        results["forensic"] = {"ok": False, "error": str(e)}

    # Insider engine
    log.info("--- Insider Engine ---")
    t0 = time.time()
    try:
        from app.engines.insider_engine import run_insider_refresh
        r = run_insider_refresh(symbols=symbols[:top_n], region="us")
        results["insider"] = r
        log.info("Insider done in %.1fs: %s", time.time() - t0, r)
    except Exception as e:
        log.error("Insider failed: %s", e)
        results["insider"] = {"ok": False, "error": str(e)}

    return results


def run_analyst(top_n: int = 500, process_limit: int | None = None, batch_size: int = 50):
    """Phase 4: Run analyst pipeline with new structured LLM schema.

    Runs in batches to avoid timeouts and track progress.
    """
    log.info("=" * 60)
    log.info("PHASE 4: ANALYST PIPELINE (top_n=%d, process_limit=%s, batch=%d)",
             top_n, process_limit, batch_size)
    log.info("=" * 60)

    from app.engines.analyst import run_analyst_latest

    limit = process_limit or top_n
    processed = 0
    results = []

    while processed < limit:
        batch = min(batch_size, limit - processed)
        log.info("--- Analyst batch %d-%d of %d ---", processed + 1, processed + batch, limit)
        t0 = time.time()
        try:
            result = run_analyst_latest(
                top_n=top_n,
                process_limit=batch,
                region="us",
            )
            elapsed = time.time() - t0
            log.info("Batch done in %.1fs: ok=%s, rows=%s",
                     elapsed, result.get("ok"), result.get("rows_written"))
            results.append(result)
        except Exception as e:
            log.error("Analyst batch failed after %.1fs: %s", time.time() - t0, e)
            results.append({"ok": False, "error": str(e)})

        processed += batch
        if processed < limit:
            log.info("Progress: %d/%d symbols processed", processed, limit)

    total_rows = sum(r.get("rows_written", 0) for r in results if isinstance(r, dict))
    log.info("Analyst pipeline complete: %d total rows written across %d batches", total_rows, len(results))
    return {"batches": len(results), "total_rows_written": total_rows, "results": results}


def main():
    parser = argparse.ArgumentParser(description="Run Dawo data pipeline")
    parser.add_argument("--phase", choices=["screener", "docloader", "signals", "analyst", "all"],
                        default="all", help="Which phase to run (default: all)")
    parser.add_argument("--top-n", type=int, default=500, help="Number of stocks (default: 500)")
    parser.add_argument("--process-limit", type=int, default=None,
                        help="Analyst process limit (default: same as top-n)")
    parser.add_argument("--batch-size", type=int, default=50,
                        help="Analyst batch size (default: 50)")
    parser.add_argument("--skip-screener", action="store_true",
                        help="Skip screener (use existing screen_results)")
    parser.add_argument("--skip-docloader", action="store_true",
                        help="Skip docloader (use existing company_docs)")
    args = parser.parse_args()

    load_env()

    # Verify DB connection
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        log.error("No DATABASE_URL set. Cannot connect to database.")
        sys.exit(1)
    log.info("Database: %s...%s", db_url[:30], db_url[-20:])

    phase = args.phase
    top_n = args.top_n

    if phase in ("screener", "all") and not args.skip_screener:
        run_screener(top_n)

    if phase in ("docloader", "all") and not args.skip_docloader:
        run_docloader(top_n)

    if phase in ("signals", "all"):
        run_signals(top_n)

    if phase in ("analyst", "all"):
        run_analyst(top_n, args.process_limit, args.batch_size)

    log.info("Pipeline complete!")


if __name__ == "__main__":
    main()
