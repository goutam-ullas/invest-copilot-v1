"""2026-05-20 — Direct backfill that calls `_persist_sell_side_ratings`
without the wrapping run_consensus_refresh loop.

Background: in `run_consensus_refresh` the per-symbol work is:

    with conn.begin_nested():
        ok = _fetch_and_store(sym, conn)
        if ok:
            _persist_sell_side_ratings(sym, conn)
            _snapshot_ratings(sym, conn)
            count += 1

If `_snapshot_ratings` (or anything after `_persist_sell_side_ratings`)
raises, the SAVEPOINT rolls back and the sell_side_ratings INSERT is
undone. The function still reports `count=1`, so the orchestrator's
"success" check is satisfied while the row never lands. Result: many
wide-pool symbols had consensus_estimates written but no
sell_side_ratings row.

This script sidesteps that by calling `_persist_sell_side_ratings`
directly on a fresh connection per symbol and committing immediately.
"""
from __future__ import annotations

import logging
import sys
import time

from sqlalchemy import text

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(__name__)


def main() -> int:
    from app.core.config import settings
    from app.db import get_engine
    from app.engines.consensus_engine import _persist_sell_side_ratings
    from app.engines.symbol_priority import get_hot_symbols, get_warm_symbols

    start = time.time()

    hot = get_hot_symbols(region="us")
    warm = get_warm_symbols(region="us")
    log.info("hot=%d warm=%d", len(hot), len(warm))

    opp_lookback = int(getattr(settings, "LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS", 30))
    opp: list[str] = []
    eng = get_engine()
    with eng.connect() as c:
        deep = c.execute(text(
            f"""
            SELECT DISTINCT symbol FROM analyst_research
            WHERE model_version = 'lead_analyst:v1'
              AND run_ts >= now() - interval '{opp_lookback} days'
              AND symbol IS NOT NULL
            """
        )).fetchall()
        opp.extend(str(r[0]) for r in deep if r[0])
        wide = c.execute(text(
            """
            SELECT DISTINCT symbol FROM universe_scores
            WHERE view = 'POSITIVE' AND region = 'us'
              AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = 'us')
              AND symbol IS NOT NULL
            """
        )).fetchall()
        opp.extend(str(r[0]) for r in wide if r[0])
    log.info("opp=%d (deep %dd + wide POSITIVE)", len(opp), opp_lookback)

    symbols = list(dict.fromkeys(hot + warm + opp))[:1000]
    log.info("dedup=%d", len(symbols))

    success = 0
    failed = 0
    for i, sym in enumerate(symbols):
        if i % 50 == 0:
            log.info("progress %d/%d (ok=%d err=%d)", i, len(symbols), success, failed)
        try:
            with eng.connect() as conn:
                ok = _persist_sell_side_ratings(sym, conn)
                if ok:
                    conn.commit()
                    success += 1
                else:
                    failed += 1
        except Exception as e:
            log.warning("symbol %s failed: %s", sym, e)
            failed += 1

    log.info("done in %.1fs: total=%d success=%d failed=%d", time.time() - start, len(symbols), success, failed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
