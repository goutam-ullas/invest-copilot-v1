#!/usr/bin/env python3
"""Phase 7.3 — universe-wide calibrator re-run.

Deterministic, zero LLM cost. Re-calibrates every symbol already present
in `symbol_assumptions` (or a `--limit`-capped subset) with
`LA_CALIBRATOR_BEAR_V2=1` so the new evidence-based `growth_bear` +
`margin_y5_bear` land in the database.

Usage:
    # Full re-run (~200 symbols, typically < 10 min):
    python -m scripts.run_calibrator

    # Small sample for canary:
    python -m scripts.run_calibrator 10
"""
from __future__ import annotations

import os
import sys
import time

# Ensure the calibrator is enabled and the new bear logic is on. Setting
# these BEFORE importing the module means the module-level ENABLED flag
# reads the right value.
os.environ.setdefault("ASSUMPTION_CALIBRATOR_ENABLED", "1")
os.environ.setdefault("LA_CALIBRATOR_BEAR_V2", "1")

from sqlalchemy import text

from app.db import get_engine
from app.engines.assumption_calibrator import calibrate_symbol


def main(limit: int | None = None, region: str = "us") -> int:
    eng = get_engine()
    with eng.connect() as conn:
        sql = (
            "SELECT DISTINCT symbol FROM symbol_assumptions "
            "WHERE region = :r ORDER BY symbol"
        )
        if limit:
            sql += " LIMIT :lim"
            params = {"r": region, "lim": limit}
        else:
            params = {"r": region}
        rows = conn.execute(text(sql), params).fetchall()

    symbols = [r[0] if not hasattr(r, "symbol") else r.symbol for r in rows]
    if not symbols:
        print(f"No symbols found in symbol_assumptions for region={region}.", file=sys.stderr)
        return 1

    print(f"Re-calibrating {len(symbols)} symbols in region={region} "
          f"(LA_CALIBRATOR_BEAR_V2={os.environ.get('LA_CALIBRATOR_BEAR_V2')})")

    ok = 0
    skipped = 0
    failed = 0
    t0 = time.time()
    for i, sym in enumerate(symbols, start=1):
        try:
            with eng.connect() as conn:
                with conn.begin():
                    result = calibrate_symbol(sym, region=region, conn=conn)
            if result is None:
                skipped += 1
            else:
                ok += 1
            if i % 25 == 0 or i == len(symbols):
                elapsed = time.time() - t0
                print(f"  [{i}/{len(symbols)}] ok={ok} skipped={skipped} failed={failed} "
                      f"elapsed={elapsed:.1f}s")
        except Exception as exc:
            failed += 1
            print(f"  {sym}: FAIL — {exc}", file=sys.stderr)

    elapsed = time.time() - t0
    print(f"\nDone in {elapsed:.1f}s: {ok} succeeded, {skipped} skipped (no data), "
          f"{failed} failed.")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    raise SystemExit(main(limit=lim))
