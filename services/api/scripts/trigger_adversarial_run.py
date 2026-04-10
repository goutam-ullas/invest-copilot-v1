#!/usr/bin/env python3
"""
Trigger adversarial analyst pipeline for top 100 symbols
(user holdings + top screener universe).

Usage (on Fly.io):
    cd /app && PYTHONPATH=. python scripts/trigger_adversarial_run.py

Usage (local, pointed at production DB):
    cd services/api && PYTHONPATH=. python scripts/trigger_adversarial_run.py
"""
from __future__ import annotations

import logging
import os
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("trigger_adversarial")

TARGET_COUNT = 100


def main():
    # Verify flag is on
    flag = os.getenv("ANALYST_ADVERSARIAL_DEBATE", "0")
    log.info("ANALYST_ADVERSARIAL_DEBATE = %s", flag)
    if flag not in ("1", "true", "yes"):
        log.error("ANALYST_ADVERSARIAL_DEBATE is not enabled! Set it to 1 first.")
        sys.exit(1)

    from sqlalchemy import text
    from app.db import get_engine
    from app.core.config import settings

    engine = get_engine()
    symbols = []

    # 1. Find user with most holdings (real user, not "default")
    with engine.connect() as conn:
        user_rows = conn.execute(text("""
            SELECT user_id, COUNT(*) as cnt FROM portfolio_positions
            WHERE symbol IS NOT NULL
            GROUP BY user_id ORDER BY cnt DESC LIMIT 5
        """)).fetchall()
        log.info("Users with holdings: %s", [(r[0][:20] if r[0] else "?", r[1]) for r in user_rows])

        user_id = user_rows[0][0] if user_rows else (
            getattr(settings, "DEFAULT_USER_ID", None) or "default"
        )
        log.info("Using user_id: %s", user_id[:30] if user_id else "None")

        # Portfolio holdings for this user
        rows = conn.execute(text("""
            SELECT DISTINCT symbol FROM portfolio_positions
            WHERE user_id = :uid AND symbol IS NOT NULL
            ORDER BY symbol
        """), {"uid": user_id}).fetchall()
        held = [r[0] for r in rows]
        log.info("Found %d held symbols: %s", len(held), held[:20])
        symbols.extend(held)

        # 2. Fill up to TARGET_COUNT from screen_results (global screener)
        existing = set(symbols)
        needed = TARGET_COUNT - len(symbols)
        if needed > 0:
            # Get latest screener run_ts
            run_ts_row = conn.execute(text(
                "SELECT MAX(run_ts) FROM screen_results"
            )).fetchone()
            if run_ts_row and run_ts_row[0]:
                run_ts = run_ts_row[0]
                log.info("Latest screener run_ts: %s", run_ts)
                rows = conn.execute(text("""
                    SELECT symbol, score_total FROM screen_results
                    WHERE run_ts = :rt AND symbol IS NOT NULL AND symbol != ''
                    ORDER BY score_total DESC NULLS LAST
                    LIMIT :lim
                """), {"rt": run_ts, "lim": needed + len(existing)}).fetchall()
                for r in rows:
                    sym = r[0]
                    if sym not in existing:
                        symbols.append(sym)
                        existing.add(sym)
                    if len(symbols) >= TARGET_COUNT:
                        break
            else:
                log.warning("No screen_results found — using holdings only")

    log.info("Total symbols to process: %d", len(symbols))
    log.info("First 20: %s", symbols[:20])
    if len(symbols) > 20:
        log.info("Last 10: %s", symbols[-10:])

    if not symbols:
        log.error("No symbols found! Exiting.")
        sys.exit(1)

    # 3. Run analyst pipeline
    # NOTE: screen_results are under user_id="default", so pass None
    # to let normalize_user_id fall back to "default"
    from app.engines.analyst import run_analyst_latest

    # Process in batches of 10 to avoid memory/timeout issues on 512MB worker
    BATCH = 10
    total_ok = 0
    total_fail = 0

    for i in range(0, len(symbols), BATCH):
        batch = symbols[i:i + BATCH]
        log.info("=== Batch %d/%d: %d symbols (%s ... %s) ===",
                 i // BATCH + 1, (len(symbols) + BATCH - 1) // BATCH,
                 len(batch), batch[0], batch[-1])
        try:
            result = run_analyst_latest(
                symbols_override=batch,
                region="us",
                user_id=None,  # uses "default" → matches screen_results
            )
            ok = result.get("ok", False)
            processed = result.get("processed", 0)
            log.info("Batch result: ok=%s processed=%s", ok, processed)
            if ok:
                total_ok += processed
            else:
                total_fail += len(batch)
                log.warning("Batch failed: %s", result.get("error", "unknown"))
        except Exception as exc:
            log.exception("Batch %d failed with exception: %s", i // BATCH + 1, exc)
            total_fail += len(batch)

    log.info("=== DONE === Processed: %d, Failed: %d, Total: %d", total_ok, total_fail, len(symbols))


if __name__ == "__main__":
    main()
