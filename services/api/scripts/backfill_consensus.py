"""2026-05-20 — one-off Sell-side consensus backfill.

Rebuilds the consensus universe (hot + warm + recent analyst_research)
and runs `run_consensus_refresh` against it. Mirrors what
`job_consensus_refresh` does in the scheduler, but runs immediately
so we don't have to wait for the next scheduled fire.

Triggered after the 2026-05-20 fix that broadened the universe (default
CONSENSUS_TOP_N raised 100 → 500 + scheduler now folds in recent
opportunity symbols from analyst_research). Existing nightly scheduler
will keep the table fresh going forward; this script catches up the
missing rows now.

Usage (on the Fly machine):
    PYTHONPATH=. python -m scripts.backfill_consensus
"""
from __future__ import annotations

import logging
import sys
import time

from sqlalchemy import text

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger(__name__)


def main() -> int:
    from app.db import get_engine
    from app.engines.consensus_engine import run_consensus_refresh
    from app.engines.symbol_priority import get_hot_symbols, get_warm_symbols

    start = time.time()

    hot = get_hot_symbols(region="us")
    warm = get_warm_symbols(region="us")
    log.info("hot=%d warm=%d", len(hot), len(warm))

    # 2026-05-20 — Use the same 30-day window as
    # LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS so we cover every symbol
    # the opportunities engine surfaces, not just the last 7 days'
    # worth.
    from app.core.config import settings
    opp_lookback_days = int(getattr(settings, "LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS", 30))
    # Two sources: analyst_research (deep pool, LA v1) +
    # universe_scores (wide pool, POSITIVE-view screener). Both feed
    # the opportunities engine.
    opp_universe: list[str] = []
    try:
        with get_engine().connect() as conn:
            deep_rows = conn.execute(text(
                f"""
                SELECT DISTINCT symbol FROM analyst_research
                WHERE model_version = 'lead_analyst:v1'
                  AND run_ts >= now() - interval '{opp_lookback_days} days'
                  AND symbol IS NOT NULL
                """
            )).fetchall()
            opp_universe.extend(str(r[0]) for r in deep_rows if r[0])
            try:
                wide_rows = conn.execute(text(
                    """
                    SELECT DISTINCT symbol FROM universe_scores
                    WHERE view = 'POSITIVE' AND region = 'us'
                      AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = 'us')
                      AND symbol IS NOT NULL
                    """
                )).fetchall()
                opp_universe.extend(str(r[0]) for r in wide_rows if r[0])
            except Exception as we:
                log.warning("wide-pool fetch failed: %s", we)
    except Exception as e:
        log.warning("opp-universe fetch failed: %s", e)
    log.info("opp_universe=%d (deep window=%dd + wide POSITIVE)", len(opp_universe), opp_lookback_days)

    symbols = list(dict.fromkeys(hot + warm + opp_universe))[:1000]
    log.info("dedup capped=%d", len(symbols))

    if not symbols:
        log.warning("nothing to refresh")
        return 0

    # 2026-05-20 — Call run_consensus_refresh per-symbol so each gets a
    # fresh connection. The engine's in-process SAVEPOINT recovery has
    # a known bug where one symbol's SQL error poisons the outer
    # transaction and starves every subsequent symbol in the same
    # batch. Opening a new connection per symbol bypasses that
    # entirely. Slower (one round-trip per) but reliable for a
    # one-shot backfill.
    total = len(symbols)
    success = 0
    failed = 0
    for i, sym in enumerate(symbols):
        if i % 25 == 0:
            log.info("progress %d/%d (ok=%d err=%d)", i, total, success, failed)
        try:
            res = run_consensus_refresh(symbols=[sym], region="us")
            if res.get("ok") and res.get("count", 0) >= 1:
                success += 1
            else:
                failed += 1
        except Exception as e:
            log.warning("symbol %s failed: %s", sym, e)
            failed += 1
    elapsed = time.time() - start
    log.info(
        "done in %.1fs: total=%d success=%d failed=%d",
        elapsed, total, success, failed,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
