#!/usr/bin/env python3
"""
Trigger full adversarial debate pipeline for ~500 symbols:
  Phase 1: All distinct holdings of Pro users
  Phase 2: Top POSITIVE from universe_scores (fill to 500)

All symbols get full 3-analyst debate (bull/bear/arbitrator) regardless
of coverage tier. Skips symbols already debated in last 3 days.

Usage (on Fly.io):
    cd /app && PYTHONPATH=. ANALYST_ADVERSARIAL_DEBATE=1 python scripts/trigger_adversarial_top500.py
"""
from __future__ import annotations

import logging
import os
import sys
import time

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("trigger_top500")

TARGET_COUNT = 500
BATCH_SIZE = 10
SKIP_DAYS = 3


def main():
    # ── 1. Gate: require ANALYST_ADVERSARIAL_DEBATE=1 ──
    flag = os.getenv("ANALYST_ADVERSARIAL_DEBATE", "0")
    log.info("ANALYST_ADVERSARIAL_DEBATE = %s", flag)
    if flag not in ("1", "true", "yes"):
        log.error("ANALYST_ADVERSARIAL_DEBATE is not enabled! Set it to 1 first.")
        sys.exit(1)

    # Force full debate for ALL symbols (not just active_coverage)
    os.environ["DEBATE_ACTIVE_COVERAGE_ONLY"] = "0"
    log.info("DEBATE_ACTIVE_COVERAGE_ONLY forced to 0 (full debate for all)")

    from sqlalchemy import text
    from app.db import get_engine

    engine = get_engine()

    with engine.connect() as conn:
        # ── 2. Find symbols already debated in last N days ──
        # Only skip symbols that have ACTUAL bull/bear content —
        # not just the adversarial_debate_used flag (which gets set
        # even when the adjudicator fails and returns empty cases).
        debated_rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM analyst_research "
            "WHERE run_ts >= (now() - interval '3 days') "
            "AND checklist_json::text LIKE '%%adversarial_debate_used%%' "
            "AND checklist_json::text LIKE '%%bull_cases%%' "
            "AND checklist_json::text NOT LIKE '%%\"bull_cases\": []%%' "
            "AND checklist_json::text NOT LIKE '%%\"bull_cases\":[]%%'"
        )).fetchall()
        already_done = {r[0] for r in debated_rows}
        log.info("Already debated (last %d days): %d symbols", SKIP_DAYS, len(already_done))

        # ── 3. Phase 1: Pro user holdings ──
        pro_holdings_rows = conn.execute(text("""
            SELECT DISTINCT pp.symbol
            FROM portfolio_positions pp
            JOIN user_subscriptions us ON us.user_id = pp.user_id
            WHERE us.plan_tier IN ('pro', 'investor')
              AND us.status = 'active'
              AND pp.symbol IS NOT NULL
              AND pp.symbol != ''
        """)).fetchall()
        pro_symbols = [r[0] for r in pro_holdings_rows if r[0] not in already_done]
        log.info("Pro user holdings: %d total, %d after skip filter",
                 len(pro_holdings_rows), len(pro_symbols))

        # ── 4. Phase 2: Universe fill from universe_scores ──
        universe_rows = conn.execute(text("""
            SELECT symbol, score_composite
            FROM universe_scores
            WHERE view = 'POSITIVE' AND region = 'us'
              AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = 'us')
            ORDER BY score_composite DESC NULLS LAST
            LIMIT :lim
        """), {"lim": TARGET_COUNT + 100}).fetchall()
        # Exclude already-done and phase-1 symbols
        phase1_set = set(pro_symbols) | already_done
        universe_syms = [r[0] for r in universe_rows if r[0] not in phase1_set]
        log.info("Universe POSITIVE: %d total, %d after filtering phase1 + already-done",
                 len(universe_rows), len(universe_syms))

        if not universe_rows and not pro_symbols:
            log.error("No symbols found! Check universe_scores and portfolio_positions.")
            sys.exit(1)

    # ── 5. Merge: pro holdings first (priority), then universe fill ──
    to_process = pro_symbols + universe_syms
    to_process = to_process[:TARGET_COUNT]

    log.info("=== Total to process: %d (Phase 1 pro: %d, Phase 2 universe: %d, skipped: %d) ===",
             len(to_process), len(pro_symbols),
             len(to_process) - len(pro_symbols), len(already_done))

    if not to_process:
        log.info("Nothing to process — all symbols already debated!")
        sys.exit(0)

    log.info("First 20: %s", to_process[:20])
    if len(to_process) > 20:
        log.info("Last 10: %s", to_process[-10:])

    # ── 6. Run analyst pipeline in batches ──
    from app.engines.analyst import run_analyst_latest
    from app.engines.symbol_priority import mark_refreshed

    total_ok = 0
    total_fail = 0
    total_batches = (len(to_process) + BATCH_SIZE - 1) // BATCH_SIZE
    start_time = time.time()

    for i in range(0, len(to_process), BATCH_SIZE):
        batch = to_process[i:i + BATCH_SIZE]
        batch_num = i // BATCH_SIZE + 1
        elapsed = time.time() - start_time
        rate = total_ok / elapsed * 60 if elapsed > 0 and total_ok > 0 else 0

        log.info("=== Batch %d/%d: %d symbols (%s ... %s) [%.1f sym/min, %.0fs elapsed] ===",
                 batch_num, total_batches, len(batch), batch[0], batch[-1],
                 rate, elapsed)
        try:
            result = run_analyst_latest(
                symbols_override=batch,
                region="us",
                user_id=None,
            )
            ok = result.get("ok", False)
            processed = result.get("processed", 0)
            log.info("Batch result: ok=%s processed=%s", ok, processed)
            if ok:
                total_ok += processed
                # Track freshness for event-driven re-analysis
                for sym in batch:
                    try:
                        mark_refreshed(sym, "analyst_debate", "us")
                    except Exception:
                        pass
            else:
                total_fail += len(batch)
                log.warning("Batch %d failed: %s", batch_num, result.get("error", "unknown"))
        except Exception as exc:
            log.exception("Batch %d failed: %s", batch_num, exc)
            total_fail += len(batch)

    elapsed_total = time.time() - start_time
    log.info("=== DONE === Processed: %d, Failed: %d, Total: %d, Time: %.1f min (%.1f sym/min)",
             total_ok, total_fail, len(to_process),
             elapsed_total / 60, total_ok / elapsed_total * 60 if elapsed_total > 0 else 0)


if __name__ == "__main__":
    main()
