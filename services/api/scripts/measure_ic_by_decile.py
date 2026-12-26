"""WHY did doubling the transfer coefficient buy nothing? Is the signal's information tail-concentrated?

The MVO backtest raised TC from 0.390 to 0.833 and moved Sharpe -0.03 (t = -0.20). `IR = IC x
sqrt(BR) x TC` says that cannot happen at constant IC -- so IC is not constant across the
cross-section. The obvious candidate: the QV score is INFORMATIVE IN ITS TAILS and noise in the
middle. A tercile sort bets only on the tails, i.e. exactly where the information is. MVO spreads
weight proportionally across the whole distribution, so it transfers more SCORE (higher TC) while
holding less ALPHA.

That is a testable claim, and it decides what to do next:

  * If the forward-return profile is MONOTONE in score, the middle carries real information, the
    tercile sort is genuinely wasteful, and the negative backtest is about something else (risk-model
    error, or simply that this book has no alpha to transfer).
  * If it is FLAT-THEN-STEEP (tail-concentrated), the correct construction is MVO restricted to the
    tails -- not MVO over the full cross-section -- and "raise TC" was the wrong objective.

Reports, per within-sector score decile: mean forward return, the spread vs the cross-section mean,
and a monotonicity count. Uses the same cells/anchors/horizon as the backtest, so it is describing
the same object.

    python scripts/measure_ic_by_decile.py --lo 2005-01
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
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
    ap.add_argument("--deciles", type=int, default=10)
    ap.add_argument("--chunk", type=int, default=12)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    _ensure_env()

    from datetime import date
    from app.evals import factor_library as flib
    from app.evals.factor_library import build, _score_factors
    from app.evals.factor_blend import _add_blends
    from app.evals.qv_pod import QV_SIG, FWD_DAYS, _monthly_anchors
    from app.evals.deep_backbone import _finite

    flib.HORIZONS = (FWD_DAYS,)
    anchors = _monthly_anchors(args.lo, args.hi or date.today().isoformat()[:7])
    D = args.deciles
    print(f"anchors {anchors[0]}..{anchors[-1]} (n={len(anchors)}) deciles={D}", flush=True)

    # per-anchor mean excess return by decile, then averaged across anchors (equal weight per
    # anchor, so a single huge cross-section cannot dominate)
    by_dec: dict = defaultdict(list)
    ics: list = []

    for i in range(0, len(anchors), args.chunk):
        chunk = anchors[i:i + args.chunk]
        cells = build(chunk, with_vol=False)
        _score_factors(cells)
        _add_blends(cells)
        for a in chunk:
            bysec = defaultdict(list)
            for r in cells.get(a, []):
                v, rr = r.get(f"_z_{QV_SIG}"), r["realized"].get(FWD_DAYS)
                if _finite(v) and rr is not None:
                    bysec[r["sector"]].append((v, rr))
            rows = []
            for _s, arr in bysec.items():
                if len(arr) < 12:
                    continue
                mu = sum(x[1] for x in arr) / len(arr)
                arr.sort(key=lambda x: x[0])
                n = len(arr)
                for j, (v, rr) in enumerate(arr):
                    # within-sector decile; excess vs that sector's own mean, so the profile is
                    # sector-neutral exactly like the book is
                    rows.append((min(D - 1, j * D // n), rr - mu, v))
            if not rows:
                continue
            agg = defaultdict(list)
            for dec, ex, _v in rows:
                agg[dec].append(ex)
            for dec, xs in agg.items():
                by_dec[dec].append(sum(xs) / len(xs))
            # rank IC on the same cross-section (Spearman via rank correlation)
            vs = sorted(range(len(rows)), key=lambda k: rows[k][2])
            rs = sorted(range(len(rows)), key=lambda k: rows[k][1])
            rv = [0] * len(rows); rr_ = [0] * len(rows)
            for p, k in enumerate(vs):
                rv[k] = p
            for p, k in enumerate(rs):
                rr_[k] = p
            m = len(rows)
            mv = (m - 1) / 2
            num = sum((rv[k] - mv) * (rr_[k] - mv) for k in range(m))
            den = math.sqrt(sum((rv[k] - mv) ** 2 for k in range(m))
                            * sum((rr_[k] - mv) ** 2 for k in range(m)))
            if den > 0:
                ics.append(num / den)
        del cells
        print(f"  ..{chunk[-1]}  anchors_done={len(ics)}", flush=True)

    out = {"n_anchors": len(ics),
           "rank_ic_mean": round(sum(ics) / len(ics), 5) if ics else None,
           "deciles": {}}
    if ics:
        m = sum(ics) / len(ics)
        sd = math.sqrt(sum((x - m) ** 2 for x in ics) / max(1, len(ics) - 1))
        out["rank_ic_t"] = round(m / (sd / math.sqrt(len(ics))), 3) if sd > 0 else None

    print(f"\n  decile   mean excess fwd ret (monthly)   t-stat    n_anchors")
    means = []
    for dec in range(D):
        v = by_dec.get(dec) or []
        if not v:
            continue
        m = sum(v) / len(v)
        sd = math.sqrt(sum((x - m) ** 2 for x in v) / max(1, len(v) - 1))
        t = m / (sd / math.sqrt(len(v))) if sd > 0 else None
        means.append(m)
        out["deciles"][dec] = {"mean_excess": round(m, 6), "t": round(t, 3) if t else None,
                               "n": len(v)}
        print(f"   {dec:>2}      {m*100:>+8.4f}%                     "
              f"{t:>+6.2f}    {len(v)}")

    # Is the profile monotone, or is the information in the tails?
    if len(means) >= 4:
        ups = sum(1 for j in range(1, len(means)) if means[j] > means[j - 1])
        mid = means[1:-1]
        out["monotone_steps"] = f"{ups}/{len(means)-1}"
        out["tail_spread"] = round(means[-1] - means[0], 6)
        out["middle_spread"] = round(max(mid) - min(mid), 6) if mid else None
        # the decisive ratio: how much of the top-minus-bottom spread the MIDDLE octiles reproduce
        if out["tail_spread"]:
            out["middle_share_of_spread"] = round(
                (means[-2] - means[1]) / out["tail_spread"], 3)
    print("\n" + json.dumps({k: v for k, v in out.items() if k != "deciles"}, indent=2))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
