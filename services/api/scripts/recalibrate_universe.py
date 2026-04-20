#!/usr/bin/env python3
"""Phase 7.9b — one-time universe recalibration to flush stale
`symbol_assumptions` rows after the Phase 7.8c + 7.9a concept-map and
enrichment-priority fixes.

Reads symbol list from `symbol_assumptions` (all ~2000 US region rows)
and calls `calibrate_and_persist` per symbol. Idempotent + resumable
via a JSON progress file (`/tmp/recal_progress.json`): SSH drops around
the 5-6 min mark when running on Fly, so a sweep across 2000 symbols
at ~1-2s per call would hit multiple disconnects. The progress file
records each completed symbol; rerunning the script skips those and
continues from the tail.

Usage:
    # Full universe recal (resume from wherever the progress file left off)
    python -m scripts.recalibrate_universe

    # Targeted subset (e.g. the 4 problem symbols after 7.9a)
    python -m scripts.recalibrate_universe PFE JNJ JPM XOM

    # Force reset progress + start over
    rm /tmp/recal_progress.json
    python -m scripts.recalibrate_universe

Progress file shape:
    {
        "started_at": "2026-04-20T10:00:00Z",
        "completed": ["AAPL", "ABBV", ...],
        "failed": {"SYMX": "error detail"},
        "total_symbols": 2047,
    }
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any

PROGRESS_FILE = os.environ.get("RECAL_PROGRESS_FILE", "/tmp/recal_progress.json")


def _load_progress() -> dict[str, Any]:
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE) as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            print(f"  ! failed to load progress: {e}; starting fresh", file=sys.stderr)
    return {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed": [],
        "failed": {},
        "total_symbols": 0,
    }


def _save_progress(prog: dict[str, Any]) -> None:
    tmp = PROGRESS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(prog, f, indent=2)
    os.replace(tmp, PROGRESS_FILE)


def _load_universe(targeted: list[str] | None = None) -> list[str]:
    """Fetch the symbol list. If targeted args were passed, use them
    directly; otherwise read the whole US region from `symbol_assumptions`."""
    if targeted:
        return [s.upper() for s in targeted]
    from app.db import get_engine
    from sqlalchemy import text
    eng = get_engine()
    with eng.connect() as c:
        rows = c.execute(text("""
            SELECT DISTINCT symbol FROM symbol_assumptions
            WHERE region = 'us'
            ORDER BY symbol
        """)).fetchall()
    return [str(r[0]) for r in rows if r[0]]


def main(argv: list[str]) -> int:
    # Late imports so the script still starts even if env isn't fully wired.
    from app.engines.assumption_calibrator import calibrate_and_persist

    targeted = argv[1:] if len(argv) > 1 else None
    symbols = _load_universe(targeted)
    print(f"Universe size: {len(symbols)} symbols"
          f" ({'targeted subset' if targeted else 'full symbol_assumptions scan'})")

    prog = _load_progress()
    prog["total_symbols"] = len(symbols)
    done = set(prog.get("completed") or [])
    failed = prog.get("failed") or {}
    already = sum(1 for s in symbols if s in done)
    print(f"Already completed in prior run: {already}")

    t_start = time.time()
    lift_count = 0  # how many ebt_fallback tier actually fired

    for i, sym in enumerate(symbols):
        if sym in done:
            continue
        t0 = time.time()
        try:
            out = calibrate_and_persist(sym, region="us")
            dt = time.time() - t0
            if out:
                my5 = out.get("margin_y5")
                prov = out.get("source_provenance") or {}
                src = prov.get("_margin_source") or prov.get("margin_y5") or "?"
                tag = f"m_y5={my5}" if my5 is not None else "m_y5=None"
                if src == "xbrl_historical":
                    lift_count += 1
                print(f"[{i+1}/{len(symbols)}] {sym:6s} {tag}  src={src}  ({dt:.1f}s)")
            else:
                print(f"[{i+1}/{len(symbols)}] {sym:6s} returned None  ({dt:.1f}s)")
            done.add(sym)
            if sym in failed:
                del failed[sym]
        except Exception as e:
            err = str(e)[:200]
            print(f"[{i+1}/{len(symbols)}] {sym:6s} ERROR: {err}", file=sys.stderr)
            failed[sym] = err

        # Persist progress every 10 symbols so SSH drop resumes cleanly
        if (i + 1) % 10 == 0:
            prog["completed"] = sorted(done)
            prog["failed"] = failed
            _save_progress(prog)

    # Final save
    prog["completed"] = sorted(done)
    prog["failed"] = failed
    prog["finished_at"] = datetime.now(timezone.utc).isoformat()
    _save_progress(prog)

    dt_total = time.time() - t_start
    print(f"\n=== recal complete in {dt_total:.0f}s ===")
    print(f"  completed: {len(done)}/{len(symbols)}")
    print(f"  xbrl_historical-sourced margins: {lift_count}")
    print(f"  failed: {len(failed)}")
    if failed:
        print("  first 10 failures:")
        for sym, err in list(failed.items())[:10]:
            print(f"    {sym}: {err[:100]}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
