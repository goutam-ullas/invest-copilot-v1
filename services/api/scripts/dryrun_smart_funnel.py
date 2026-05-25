#!/usr/bin/env python3
"""Dry-run the smart funnel against production data WITHOUT enabling it in the
live selection path. Shows what the multi-channel funnel would surface vs the
legacy screener top, the per-channel breakdown, and sector diversity.

Usage:  python scripts/dryrun_smart_funnel.py
"""
from __future__ import annotations

from collections import Counter

from sqlalchemy import text

from app.db import get_engine
from app.engines.candidate_generator import get_smart_candidates


def main() -> int:
    eng = get_engine()
    with eng.connect() as conn:
        sc = get_smart_candidates(conn, region="us")
        # legacy comparison: current opportunity cap (top 50 by score)
        legacy = set()
        try:
            srt = conn.execute(text("SELECT MAX(run_ts) FROM screen_results WHERE region='us'")).scalar()
            if srt is not None:
                rows = conn.execute(text(
                    "SELECT symbol FROM screen_results WHERE run_ts=:rt AND region='us' "
                    "AND score_total IS NOT NULL ORDER BY score_total DESC LIMIT 50"
                ), {"rt": srt}).fetchall()
                legacy = {(r[0] or "").upper() for r in rows}
        except Exception:
            pass

    sel = sc.get("symbols") or []
    by = sc.get("by_symbol") or {}
    print("=== smart funnel dry-run (flag stays OFF) ===")
    print(f"candidates pre-cap: {sc.get('n_candidates_pre_cap')}  ->  selected: {sc.get('n_selected')}  "
          f"(+{len(sc.get('holdout') or [])} holdout)")
    print(f"channel_counts: {sc.get('channel_counts')}")
    new_vs_legacy = [s for s in sel if s not in legacy]
    print(f"\nNEW names the funnel adds beyond legacy top-50: {len(new_vs_legacy)}")
    print(f"  sample: {new_vs_legacy[:25]}")
    # multi-channel (strongest) names
    multi = sorted([(s, e["channels"]) for s, e in by.items() if len(e["channels"]) > 1],
                   key=lambda x: -len(x[1]))
    print(f"\nmulti-channel names (surfaced by >1 channel): {len(multi)}")
    for s, ch in multi[:15]:
        print(f"  {s.ljust(6)} {ch}")
    # sector diversity
    secs = Counter((by[s]["sector"] or "Unknown") for s in sel)
    print(f"\nsector spread: {dict(secs.most_common())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
