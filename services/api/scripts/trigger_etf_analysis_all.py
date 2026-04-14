#!/usr/bin/env python3
"""One-time batch: generate ETF analysis + verdicts for all seeded ETFs.

Usage:
    cd services/api
    source .venv/bin/activate
    PYTHONPATH=. python scripts/trigger_etf_analysis_all.py

On Fly.io:
    fly ssh console -C "cd /app && python scripts/trigger_etf_analysis_all.py"
"""
from __future__ import annotations

import logging
import sys
import time

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def main():
    from sqlalchemy import text
    from app.db import get_engine
    from app.engines.etf_analysis_engine import fetch_etf_analysis, run_etf_analysis
    from app.engines.etf_verdict_engine import run_etf_verdict

    eng = get_engine()

    # 1. Get all symbols from etf_reference
    with eng.connect() as conn:
        rows = conn.execute(text("SELECT symbol FROM etf_reference ORDER BY symbol")).fetchall()
    all_etfs = [r[0] for r in rows]
    log.info("Found %d ETFs in etf_reference", len(all_etfs))

    # 2. Check which already have analysis
    need_analysis = []
    need_verdict = []
    for sym in all_etfs:
        existing = fetch_etf_analysis(sym)
        if existing is None:
            need_analysis.append(sym)
            need_verdict.append(sym)
        elif not existing.get("verdict"):
            need_verdict.append(sym)

    log.info("Need analysis: %d, need verdict: %d", len(need_analysis), len(need_verdict))

    # 3. Generate analysis
    ok_analysis = 0
    fail_analysis = 0
    for i, sym in enumerate(need_analysis):
        log.info("[%d/%d] Generating analysis for %s...", i + 1, len(need_analysis), sym)
        try:
            result = run_etf_analysis(sym)
            if result.get("ok"):
                ok_analysis += 1
            else:
                fail_analysis += 1
                log.warning("  %s analysis failed: %s", sym, result.get("error"))
        except Exception as e:
            fail_analysis += 1
            log.error("  %s analysis exception: %s", sym, e)
        time.sleep(0.5)  # rate limit

    log.info("Analysis: %d ok, %d failed", ok_analysis, fail_analysis)

    # 4. Generate verdicts
    ok_verdict = 0
    fail_verdict = 0
    for i, sym in enumerate(need_verdict):
        log.info("[%d/%d] Generating verdict for %s...", i + 1, len(need_verdict), sym)
        try:
            result = run_etf_verdict(sym)
            if result.get("ok"):
                ok_verdict += 1
            else:
                fail_verdict += 1
                log.warning("  %s verdict failed: %s", sym, result.get("error"))
        except Exception as e:
            fail_verdict += 1
            log.error("  %s verdict exception: %s", sym, e)
        time.sleep(0.5)

    log.info("Verdict: %d ok, %d failed", ok_verdict, fail_verdict)
    log.info("Done! Total ETFs: %d", len(all_etfs))


if __name__ == "__main__":
    main()
