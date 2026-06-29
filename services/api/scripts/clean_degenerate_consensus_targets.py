#!/usr/bin/env python3
"""One-off backfill: NULL the target fields of degenerate (zero-dispersion)
``sell_side_ratings`` rows.

A degenerate row has ``target_mean == target_low == target_high`` across enough
analysts that real dispersion is expected — FMP's price-target endpoint
intermittently writes such corrupt triads (observed META $735/$735/$735,
NVDA $139/$139/$139). Read raw, they surface as a "Street consensus" that flatly
contradicts the authoritative ranged value.

The persist guard (``consensus_engine._persist_sell_side_ratings_fmp``) now nulls
new degenerate writes AND supersedes existing degenerate rows for a symbol on its
next refresh; the read path (``get_guarded_consensus_target`` + the inline guards)
skips any that survive. This script backfills the cleanup for rows written before
those guards existed, on names that may not get a fresh refresh soon.

Idempotent. The thin-coverage carve-out matches ``_consensus_target_degenerate``:
a legitimately 1–2 analyst single-target name (mean==high==low) is left alone.

Usage (from services/api, with NEON_CONN_STR in env — e.g. on the Fly machine):
    PYTHONPATH=. python scripts/clean_degenerate_consensus_targets.py            # dry-run (read-only)
    PYTHONPATH=. python scripts/clean_degenerate_consensus_targets.py --apply    # write
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.db import get_engine
from app.engines.consensus_engine import (
    CONSENSUS_MIN_ANALYSTS_FOR_TARGET_DISPERSION as MIN_N,
    _consensus_target_degenerate,
)


def main(apply: bool) -> int:
    eng = get_engine()

    # All identical-triad rows; the Python predicate then applies the
    # analyst-count threshold so this matches the engine guard exactly.
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT id, symbol, region, target_mean, target_high, target_low,
                   (COALESCE(strong_buy_count, 0) + COALESCE(buy_count, 0)
                    + COALESCE(hold_count, 0) + COALESCE(sell_count, 0)
                    + COALESCE(strong_sell_count, 0)) AS n_analysts,
                   run_ts
            FROM sell_side_ratings
            WHERE target_mean IS NOT NULL
              AND target_mean = target_low
              AND target_low = target_high
            ORDER BY symbol, region, run_ts
        """)).mappings().all()

    degenerate_ids: list = []
    by_symbol: dict = {}
    skipped_thin = 0
    for r in rows:
        n = int(r["n_analysts"] or 0)
        if _consensus_target_degenerate(
            r["target_mean"], r["target_high"], r["target_low"], n or None
        ):
            degenerate_ids.append(r["id"])
            by_symbol.setdefault((r["symbol"], r["region"]), []).append(
                (r["target_mean"], n, str(r["run_ts"]))
            )
        else:
            skipped_thin += 1

    print(
        f"Scanned {len(rows)} identical-triad row(s): "
        f"{len(degenerate_ids)} degenerate across {len(by_symbol)} symbol(s), "
        f"{skipped_thin} left alone (thin 1-2 analyst coverage)."
    )
    for (sym, reg), items in sorted(by_symbol.items()):
        latest = items[-1]
        print(
            f"  {sym} [{reg}]: {len(items)} row(s); "
            f"latest mean={latest[0]} n_analysts={latest[1]} @ {latest[2]}"
        )

    if not degenerate_ids:
        print("Nothing to clean.")
        return 0
    if not apply:
        print("\nDRY-RUN: pass --apply to NULL these rows' target_mean/low/high.")
        return 0

    # Single WHERE-based UPDATE mirroring the engine's supersede predicate
    # (identical triad AND analyst-count threshold OR no counts). Dialect-safe.
    with eng.begin() as conn:
        res = conn.execute(text("""
            UPDATE sell_side_ratings
               SET target_mean = NULL, target_low = NULL, target_high = NULL
             WHERE target_mean IS NOT NULL
               AND target_mean = target_low
               AND target_low = target_high
               AND (
                     (COALESCE(strong_buy_count, 0) + COALESCE(buy_count, 0)
                      + COALESCE(hold_count, 0) + COALESCE(sell_count, 0)
                      + COALESCE(strong_sell_count, 0)) >= :min_n
                  OR (COALESCE(strong_buy_count, 0) + COALESCE(buy_count, 0)
                      + COALESCE(hold_count, 0) + COALESCE(sell_count, 0)
                      + COALESCE(strong_sell_count, 0)) = 0
               )
        """), {"min_n": MIN_N})
    print(f"\nAPPLIED: nulled target fields on {res.rowcount} row(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
