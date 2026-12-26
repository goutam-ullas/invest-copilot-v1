"""Populate `score_calibration_history` — the calibrator's memory, so forward seals are cheap.

The walk-forward calibrator needs {anchor: {bin: mean excess return}} for every anchor before the one
it is fitting. Deriving that by replaying the panel costs ~20 minutes, which is fine once and
impossible on every monthly seal. This writes it down.

IDEMPOTENT by (model_version, region, anchor, bin) — safe to re-run and to interrupt. That matters
more than it looks: duplicated rows would silently double-weight the replayed anchors inside every
later fit, and no downstream check would catch it.

Note this script computes ONLY the realised bin means. It performs no fitting and makes no forward
claim, so it carries no lookahead risk of its own — the PIT rule lives in `fit_walk_forward`, which
filters `anchor < :a` against whatever this table holds.

    python scripts/backfill_score_calibration.py --lo 2005-01
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lo", default="2005-01")
    ap.add_argument("--hi", default=None)
    ap.add_argument("--chunk", type=int, default=12)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    _ensure_env()

    from datetime import date
    from app.evals import factor_library as flib
    from app.evals.factor_library import build, _score_factors
    from app.evals.factor_blend import _add_blends
    from app.evals.qv_pod import QV_SIG, FWD_DAYS, _monthly_anchors
    from app.evals.deep_backbone import _finite
    from app.evals import score_calibration as sc
    from app.db import get_engine

    flib.HORIZONS = (FWD_DAYS,)
    anchors = _monthly_anchors(args.lo, args.hi or date.today().isoformat()[:7])
    print(f"anchors {anchors[0]}..{anchors[-1]} (n={len(anchors)}) dry_run={args.dry_run}", flush=True)

    eng = get_engine()
    written = skipped = 0
    t0 = time.time()

    for i in range(0, len(anchors), args.chunk):
        chunk = anchors[i:i + args.chunk]
        cells = build(chunk, with_vol=False)
        _score_factors(cells)
        _add_blends(cells)
        for a in chunk:
            scores, sectors, rets = {}, {}, {}
            for r in cells.get(a, []):
                v, rr = r.get(f"_z_{QV_SIG}"), r["realized"].get(FWD_DAYS)
                if _finite(v) and rr is not None:
                    scores[r["ticker"]] = v
                    sectors[r["ticker"]] = r["sector"]
                    rets[r["ticker"]] = rr
            if len(scores) < 50:
                skipped += 1
                continue
            bins = sc.assign_bins(scores, sectors)
            bm = sc.bin_excess_returns(bins, rets, sectors)
            if not bm:
                skipped += 1
                continue
            n_by_bin = defaultdict(int)
            for _s, b in bins.items():
                n_by_bin[int(b)] += 1
            if args.dry_run:
                written += len(bm)
                continue
            with eng.connect() as c:
                written += sc.save_history(c, a, bm, dict(n_by_bin))
                c.commit()
        del cells
        print(f"  ..{chunk[-1]}  t={time.time()-t0:.0f}s  rows={written} skipped={skipped}",
              flush=True)

    # verification: the table must reconstruct the shape we already measured independently
    out = {"rows_written": written, "anchors_skipped": skipped, "dry_run": args.dry_run}
    if not args.dry_run:
        with eng.connect() as c:
            hist = sc.load_history(c)
            out["anchors_in_table"] = len(hist)
            calib = sc.calibrator_from_db(c, "2099-01-01")
            ev = calib.fit_walk_forward("2099-01-01")
            out["fitted_map"] = {b: round(v, 6) for b, v in sorted((ev or {}).items())}
            out["shape_stability"] = calib.shape_stability()
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
