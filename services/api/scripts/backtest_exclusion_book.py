"""N3 — can the short-side alpha be harvested LONG-ONLY, as an exclusion?

PRE-REGISTERED: `docs/forecasting/prereg-exclusion-book-v1.md`. The bar and the kill were fixed
before this file existed.

    A   within-sector TOP TERCILE          (production, qv_active:v1)
    E1  exclude D0, equal-weight D1-D9     (PRIMARY)
    E2  exclude D0+D1, equal-weight D2-D9

All long-only, all measured as ACTIVE return against the SAME sector-matched benchmark, all costed
through cost_model at the same AUM. The hypothesis is an INFORMATION-RATIO trade, not a return trade:
E1 is expected to earn roughly HALF the gross alpha (1.38%/yr vs 2.65%/yr from the decile profile)
and to win, if it wins, on tracking error, turnover and capacity.

The fourth gate is a MECHANISM gate: turnover must be <= 0.75x A's. If it is not, the capacity story
is not what is driving any IR gain, and the result is a FAIL regardless of the other three.

    python scripts/backtest_exclusion_book.py --lo 2005-01
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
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


def build_arms(qual: dict, bins: dict, nsec: int, tercile: float):
    """(benchmark, {arm: weights}) for ONE anchor. Pure, so the guards can exercise it.

    `qual` is {sector: [(score, symbol), ...]} for sectors clearing the name floor. Note the score is
    the ONLY input besides the bin map — realized returns are deliberately NOT a parameter, so no
    future information can reach a weight even by accident.

    Every arm and the benchmark are built from the SAME `qual`, so no arm can hold a name the
    benchmark cannot, and the active return of each is measured against one common object."""
    bench: dict = {}
    wA: dict = {}
    wE1: dict = {}
    wE2: dict = {}
    for _s, arr in qual.items():
        arr_sorted = sorted(arr, key=lambda x: x[0])
        n = len(arr_sorted)
        for _v, sym in arr_sorted:
            bench[sym] = bench.get(sym, 0.0) + 1.0 / (nsec * n)
        k = max(1, int(n * tercile))
        for _v, sym in arr_sorted[-k:]:
            wA[sym] = wA.get(sym, 0.0) + 1.0 / (nsec * k)
        keep1 = [sym for _v, sym in arr_sorted if bins.get(sym, 0) >= 1]
        keep2 = [sym for _v, sym in arr_sorted if bins.get(sym, 0) >= 2]
        if keep1:
            for sym in keep1:
                wE1[sym] = wE1.get(sym, 0.0) + 1.0 / (nsec * len(keep1))
        if keep2:
            for sym in keep2:
                wE2[sym] = wE2.get(sym, 0.0) + 1.0 / (nsec * len(keep2))
    return bench, {"A": wA, "E1": wE1, "E2": wE2}


def _stats(series: dict) -> dict:
    v = [series[k] for k in sorted(series)]
    n = len(v)
    if n < 6:
        return {"n": n}
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / max(1, n - 1))
    peak = cum = mdd = 0.0
    for x in v:
        cum += x
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)
    return {"n": n,
            "active_return_ann": round(mu * 12, 5),
            "tracking_error_ann": round(sd * math.sqrt(12), 5),
            "information_ratio": round(mu / sd * math.sqrt(12), 4) if sd > 0 else None,
            "max_dd": round(mdd, 4),
            "t": round(mu / (sd / math.sqrt(n)), 3) if sd > 0 else None}


def _ir(v):
    if len(v) < 6:
        return 0.0
    m = sum(v) / len(v)
    s = math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))
    return m / s * math.sqrt(12) if s > 0 else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lo", default="2005-01")
    ap.add_argument("--hi", default=None)
    ap.add_argument("--chunk", type=int, default=12)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    _ensure_env()

    from datetime import date
    from app.evals import factor_library as flib
    from app.evals.factor_library import build, _score_factors
    from app.evals.factor_blend import _add_blends
    from app.evals import cost_model as cm
    from app.evals.qv_pod import QV_SIG, TERCILE, FWD_DAYS, _monthly_anchors
    from app.evals.deep_backbone import _finite
    from app.evals.score_calibration import assign_bins
    from app.evals.deflated_sharpe import deflated_sharpe

    flib.HORIZONS = (FWD_DAYS,)
    anchors = _monthly_anchors(args.lo, args.hi or date.today().isoformat()[:7])
    print(f"anchors {anchors[0]}..{anchors[-1]} (n={len(anchors)})", flush=True)

    det: dict = {k: {} for k in ("A", "E1", "E2")}
    active_share: dict = {k: [] for k in ("A", "E1", "E2")}
    t0 = time.time()

    for i in range(0, len(anchors), args.chunk):
        chunk = anchors[i:i + args.chunk]
        cells = build(chunk, with_vol=False)
        _score_factors(cells)
        _add_blends(cells)
        for a in chunk:
            bysec, sectors, rets, scores = defaultdict(list), {}, {}, {}
            for r in cells.get(a, []):
                v, rr = r.get(f"_z_{QV_SIG}"), r["realized"].get(FWD_DAYS)
                if _finite(v) and rr is not None:
                    bysec[r["sector"]].append((v, r["ticker"]))
                    sectors[r["ticker"]] = r["sector"]
                    rets[r["ticker"]] = rr
                    scores[r["ticker"]] = v
            if len(scores) < 50:
                continue

            # BENCHMARK — identical for every arm. Equal weight within each qualifying sector, then
            # equal weight across sectors: the same construction the published active number is
            # measured against. Sectors below the 12-name floor are excluded from BOTH the benchmark
            # and every arm, so no arm can hold a name the benchmark cannot.
            qual = {s: arr for s, arr in bysec.items() if len(arr) >= 12}
            if not qual:
                continue
            nsec = len(qual)
            # decile bins, WITHIN sector, from this anchor's own cross-section (a rank needs no
            # history, so this is PIT by construction)
            sub_scores = {sym: v for _s, arr in qual.items() for v, sym in arr}
            bins = assign_bins(sub_scores, sectors, n_bins=10)
            bench, arms = build_arms(qual, bins, nsec, TERCILE)

            br = sum(bench[s] * rets[s] for s in bench if s in rets)
            for arm, w in arms.items():
                if not w:
                    continue
                det[arm][a] = {"w": w,
                               "ret": sum(w[s] * rets[s] for s in w if s in rets) - br}
                # active share vs the benchmark: 0.5 * sum|w_book - w_bench|
                active_share[arm].append(
                    0.5 * sum(abs(w.get(s, 0.0) - bench.get(s, 0.0))
                              for s in set(w) | set(bench)))
        del cells
        print(f"  ..{chunk[-1]}  t={time.time()-t0:.0f}s  "
              + " ".join(f"{k}={len(v)}" for k, v in det.items()), flush=True)

    # ---- costs, identical treatment per arm --------------------------------------------------
    def _net(d: dict):
        anc = sorted(d)
        out, turns = {}, []
        for j, a in enumerate(anc):
            prev = d[anc[j - 1]].get("w") if j > 0 else None
            c = cm.rebalance_cost(prev, d[a]["w"], "long_only")
            if prev:
                turns.append(0.5 * sum(abs(d[a]["w"].get(s, 0.0) - prev.get(s, 0.0))
                                       for s in set(d[a]["w"]) | set(prev)))
            out[a[:7]] = d[a]["ret"] - c
        return out, (sum(turns) / len(turns) if turns else None)

    ser, turn = {}, {}
    for k, v in det.items():
        if v:
            ser[k], turn[k] = _net(v)
    common = sorted(set.intersection(*[set(s) for s in ser.values()]))
    ser = {k: {m: v[m] for m in common} for k, v in ser.items()}

    out = {"span": f"{common[0]}..{common[-1]}", "n_months": len(common),
           "arms": {k: _stats(v) for k, v in ser.items()},
           "one_way_turnover": {k: round(t, 4) for k, t in turn.items() if t is not None},
           "active_share": {k: round(sum(v) / len(v), 4)
                            for k, v in active_share.items() if v},
           "n_positions_mean": {k: round(sum(len(x["w"]) for x in d.values()) / max(1, len(d)), 1)
                                for k, d in det.items() if d}}

    # ---- the PRE-REGISTERED bar: E1 vs A -----------------------------------------------------
    vA = [ser["A"][m] for m in common]
    vE = [ser["E1"][m] for m in common]
    random.seed(23)
    B = 5000
    wins = sum(1 for _ in range(B)
               if (lambda idx: _ir([vE[i] for i in idx]) > _ir([vA[i] for i in idx]))(
                   [random.randrange(len(common)) for _ in range(len(common))]))
    p_better = wins / B

    def _period(v):
        m = sum(v) / len(v)
        s = math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))
        return m / s if s > 0 else 0.0
    trials = [_period([ser[k][m] for m in common]) for k in ser]
    dres = deflated_sharpe(vE, n_trials=6, trial_sharpes=trials)
    dsr = dres.get("deflated_sharpe_prob") if isinstance(dres, dict) else None
    if dres.get("ok") and dsr is None:
        raise RuntimeError(f"deflated_sharpe ok but no prob: {list(dres)}")

    ddA, ddE = out["arms"]["A"]["max_dd"], out["arms"]["E1"]["max_dd"]
    tA, tE = turn.get("A"), turn.get("E1")
    g1 = p_better >= 0.90
    g2 = abs(ddE) <= abs(ddA)
    g3 = (dsr or 0) >= 0.95
    g4 = (tE is not None and tA is not None and tE <= 0.75 * tA)
    out["PREREG"] = {
        "gate_1_bootstrap_p_E1_beats_A": round(p_better, 4), "gate_1_pass": g1,
        "gate_2_maxdd": f"{ddE} vs A {ddA}", "gate_2_pass": g2,
        "gate_3_deflated_sharpe": round(dsr, 4) if dsr else None, "gate_3_pass": g3,
        "gate_4_MECHANISM_turnover": (f"{tE} vs 0.75x A ({round(0.75 * tA, 4)})"
                                      if tA and tE else "unavailable"),
        "gate_4_pass": g4,
        "VERDICT": ("PASS — forward-register, do NOT adopt" if (g1 and g2 and g3 and g4)
                    else "KILL — long-only exclusion route closed; equity leg exhausted"),
    }
    out["series"] = ser
    print(json.dumps({k: v for k, v in out.items() if k != "series"}, indent=2, default=str))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=2, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
