"""2E — does calibrating score → expected return rescue the construction lever?

PRE-REGISTERED: `docs/forecasting/prereg-score-calibration-v1.md`. The pass bar and the kill
criterion were fixed BEFORE this file existed, because the non-monotonicity that motivates the work
was found by inspecting the full in-sample decile profile.

Four arms, identical anchors / cells / costs / borrow / HTB exclusions / gross:

    A  raw z          -> within-sector tercile      (PRODUCTION baseline)
    B  raw z          -> MVO theta=1                (the 2B result, already lost)
    C  calibrated E[r] -> proportional to alpha
    D  calibrated E[r] -> MVO theta=1               (PRIMARY)

PRIMARY TEST: long-only ACTIVE Sharpe, D vs A. Long-only active is the only book with surviving
alpha, so it is the only place a construction change can legitimately be judged. Beating arm B is
NOT a result -- B already lost to A.

The calibrator is strictly walk-forward: at each anchor it is fitted on anchors < that anchor, and
refuses (falls back to the raw score) below 36 prior anchors.

    python scripts/backtest_score_calibration.py --lo 2005-01 --book long_only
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


def _stats(series: dict) -> dict:
    v = [series[k] for k in sorted(series)]
    n = len(v)
    if n < 6:
        return {"n": n}
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / max(1, n - 1))
    peak = cum = 0.0
    mdd = 0.0
    for x in v:
        cum += x
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)
    return {"n": n, "ann_return": round(mu * 12, 5), "ann_vol": round(sd * math.sqrt(12), 5),
            "sharpe": round(mu / sd * math.sqrt(12), 4) if sd > 0 else None,
            "max_dd": round(mdd, 4),
            "t": round(mu / (sd / math.sqrt(n)), 3) if sd > 0 else None}


def _sharpe(v):
    if len(v) < 6:
        return 0.0
    m = sum(v) / len(v)
    s = math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))
    return m / s * math.sqrt(12) if s > 0 else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lo", default="2005-01")
    ap.add_argument("--hi", default=None)
    ap.add_argument("--book", default="long_only", choices=["ls", "long_only"])
    ap.add_argument("--chunk", type=int, default=12)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    _ensure_env()

    from datetime import date
    from app.evals import factor_library as flib
    from app.evals.factor_library import build, _score_factors
    from app.evals.factor_blend import _add_blends
    from app.evals import borrow_costs as bc
    from app.evals import cost_model as cm
    from app.evals import realized as rz
    from app.evals.qv_pod import (QV_SIG, TERCILE, FWD_DAYS, WINSOR, BORROW_EXCLUDE_HTB,
                                  BORROW_MULTIPLIER, _monthly_anchors)
    from app.evals.deep_backbone import _finite
    from app.evals.risk_model import estimate
    from app.evals.mvo import book_weights_mvo
    from app.evals.score_calibration import Calibrator, assign_bins, bin_excess_returns
    from app.evals.deflated_sharpe import deflated_sharpe
    from app.db import get_engine

    flib.HORIZONS = (FWD_DAYS,)
    anchors = _monthly_anchors(args.lo, args.hi or date.today().isoformat()[:7])
    print(f"anchors {anchors[0]}..{anchors[-1]} (n={len(anchors)}) book={args.book}", flush=True)

    eng = get_engine()
    calib = Calibrator()
    det: dict = {k: {} for k in "ABCD"}
    chars_by_anchor, bench_by_anchor = {}, {}
    n_fallback = 0
    t0 = time.time()

    for i in range(0, len(anchors), args.chunk):
        chunk = anchors[i:i + args.chunk]
        cells = build(chunk, with_vol=False)
        _score_factors(cells)
        _add_blends(cells)
        for a in chunk:
            bysec, sectors, chars, rets, scores = defaultdict(list), {}, {}, {}, {}
            for r in cells.get(a, []):
                v, rr = r.get(f"_z_{QV_SIG}"), r["realized"].get(FWD_DAYS)
                if _finite(v) and rr is not None:
                    bysec[r["sector"]].append((v, rr, r["ticker"]))
                    sectors[r["ticker"]] = r["sector"]
                    chars[r["ticker"]] = (r.get("_px"), r.get("_mktcap"))
                    rets[r["ticker"]] = rr
                    scores[r["ticker"]] = v
            if not bysec:
                continue
            chars_by_anchor[a] = chars

            ftd_ok = bc.has_ftd_coverage(a)
            ftd = None
            if ftd_ok:
                with eng.connect() as c:
                    ftd = bc.ftd_htb_symbols(c, a)

            # ---- CALIBRATION, fitted on anchors STRICTLY BEFORE a --------------------------
            bins = assign_bins(scores, sectors)
            ev_map = calib.fit_walk_forward(a)          # None below the prior-anchor floor
            if ev_map is None:
                n_fallback += 1
                alpha_cal = dict(scores)                 # explicit fallback to the raw score
            else:
                alpha_cal = {s: ev_map.get(b) for s, b in bins.items() if b in ev_map}
                alpha_cal = {s: v for s, v in alpha_cal.items() if v is not None}
            # observe AFTER fitting, so this anchor only informs LATER anchors
            calib.observe(a, bin_excess_returns(bins, rets, sectors))

            # ---- arm A: production tercile --------------------------------------------------
            sec_ls, wmap, lo_w, bench_w = [], {}, {}, {}
            for _s, arr in bysec.items():
                if len(arr) < 12:
                    continue
                b = rz.clip_bounds([x[1] for x in arr], WINSOR)
                if b:
                    arr = [(v, rz.clip(rr, b), sym) for v, rr, sym in arr]
                arr.sort(key=lambda x: x[0])
                k = max(1, int(len(arr) * TERCILE))
                longs, shorts = arr[-k:], arr[:k]
                for _v, _rr, sym in longs:
                    lo_w[sym] = lo_w.get(sym, 0.0) + 1.0 / k
                for _v, _rr, sym in arr:
                    bench_w[sym] = bench_w.get(sym, 0.0) + 1.0 / len(arr)
                if BORROW_EXCLUDE_HTB:
                    shorts = [x for x in shorts
                              if not bc.hard_to_borrow_at(x[2], *(chars.get(x[2]) or (None, None)),
                                                          ftd, ftd_available=ftd_ok)]
                if not shorts:
                    continue
                sec_ls.append(sum(x[1] for x in longs) / k
                              - sum(x[1] for x in shorts) / len(shorts))
                for x in longs:
                    wmap[x[2]] = wmap.get(x[2], 0.0) + 1.0 / k
                for x in shorts:
                    wmap[x[2]] = wmap.get(x[2], 0.0) - 1.0 / len(shorts)
            if not sec_ls or len(scores) < 50:
                continue
            nsec = len(sec_ls)

            def _ret(w, bw=None):
                r = sum(w[s] * rets[s] for s in w if s in rets)
                if bw:
                    r -= sum(bw[s] * rets[s] for s in bw if s in rets)
                return r

            if args.book == "long_only":
                bw = {t: v / nsec for t, v in bench_w.items()}
                bench_by_anchor[a] = bw
                wA = {t: v / nsec for t, v in lo_w.items()}
                det["A"][a] = {"w": wA, "ret": _ret(wA, bw)}
            else:
                wA = {t: v / nsec for t, v in wmap.items()}
                det["A"][a] = {"w": wA, "ret": sum(sec_ls) / nsec}
                bw = None

            # ---- shared: risk model + HTB-filtered universes --------------------------------
            with eng.connect() as c:
                rm = estimate(c, a, list(scores), sectors)
            if rm is None:
                continue

            def _htb_filter(d):
                if not BORROW_EXCLUDE_HTB or args.book == "long_only":
                    return dict(d)
                return {s: v for s, v in d.items()
                        if not bc.hard_to_borrow_at(s, *(chars.get(s) or (None, None)),
                                                    ftd, ftd_available=ftd_ok)}

            scale = 2.0 if args.book != "long_only" else 1.0

            # ---- arms B and D: MVO on raw z, then on calibrated E[r] ------------------------
            for arm, alph in (("B", scores), ("D", alpha_cal)):
                w, d = book_weights_mvo(_htb_filter(alph), sectors, rm, book_type=args.book,
                                        risk_weight=1.0, return_diagnostics=True)
                if d.get("ok") and w:
                    w = {s: v * scale for s, v in w.items()}
                    det[arm][a] = {"w": w, "ret": _ret(w, bw)}

            # ---- arm C: proportional to the calibrated alpha, same caps via the projector ----
            ac = _htb_filter(alpha_cal)
            if ac:
                if args.book == "long_only":
                    pos = {s: max(0.0, v) for s, v in ac.items()}
                    tot = sum(pos.values())
                    wC = {s: v / tot for s, v in pos.items() if v > 0} if tot > 0 else {}
                else:
                    mu = sum(ac.values()) / len(ac)
                    dm = {s: v - mu for s, v in ac.items()}
                    g = sum(abs(v) for v in dm.values())
                    wC = {s: 2.0 * v / g for s, v in dm.items()} if g > 0 else {}
                if wC:
                    det["C"][a] = {"w": wC, "ret": _ret(wC, bw)}
        del cells
        print(f"  ..{chunk[-1]}  t={time.time()-t0:.0f}s  A={len(det['A'])} B={len(det['B'])} "
              f"C={len(det['C'])} D={len(det['D'])}  fallback={n_fallback}", flush=True)

    # ---- costs + borrow, applied identically to every arm -------------------------------------
    def _net(d: dict) -> dict:
        anc = sorted(d)
        out = {}
        for j, a in enumerate(anc):
            c = cm.rebalance_cost(d[anc[j - 1]].get("w") if j > 0 else None, d[a]["w"], args.book)
            sh = {s: -v for s, v in d[a]["w"].items() if v < 0}
            tot = sum(sh.values())
            sw = {s: v / tot for s, v in sh.items()} if tot > 0 else {}
            borrow = bc.monthly_short_drag(sw, chars_by_anchor.get(a, {}),
                                           multiplier=BORROW_MULTIPLIER) if sw else 0.0
            out[a[:7]] = d[a]["ret"] - c - borrow
        return out

    ser = {k: _net(v) for k, v in det.items() if v}
    common = sorted(set.intersection(*[set(s) for s in ser.values()])) if len(ser) == 4 else []
    ser = {k: {m: v[m] for m in common} for k, v in ser.items()}

    out = {"book": args.book, "span": f"{common[0]}..{common[-1]}" if common else None,
           "n_months": len(common), "n_calibration_fallback_anchors": n_fallback,
           "arms": {k: _stats(v) for k, v in ser.items()},
           "shape_stability": calib.shape_stability()}

    # ---- the PRE-REGISTERED bar: arm D vs arm A ------------------------------------------------
    if len(common) > 24 and "A" in ser and "D" in ser:
        vA = [ser["A"][m] for m in common]
        vD = [ser["D"][m] for m in common]
        random.seed(11)
        B = 5000
        wins = 0
        for _ in range(B):
            idx = [random.randrange(len(common)) for _ in range(len(common))]
            if _sharpe([vD[i] for i in idx]) > _sharpe([vA[i] for i in idx]):
                wins += 1
        p_better = wins / B
        ddA, ddD = out["arms"]["A"]["max_dd"], out["arms"]["D"]["max_dd"]
        # PERIOD (not annualised) Sharpes of every specification actually tried -- their dispersion
        # is what sets the selection penalty. n_trials=4 was fixed in the pre-registration and is
        # not revised downward here.
        def _period_sharpe(v):
            m = sum(v) / len(v)
            sd = math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))
            return m / sd if sd > 0 else 0.0
        trials = [_period_sharpe([ser[k][m] for m in common]) for k in "ABCD" if k in ser]
        dsr_res = deflated_sharpe(vD, n_trials=4, trial_sharpes=trials)
        # KEY NAME MATTERS: it is `deflated_sharpe_prob`. Reading a wrong key returns None, which
        # collapses to g3=False and prints an automatic "KILL" that looks like a measurement. Assert
        # the shape rather than trusting the lookup.
        dsr = dsr_res.get("deflated_sharpe_prob") if isinstance(dsr_res, dict) else None
        if dsr_res.get("ok") and dsr is None:
            raise RuntimeError(f"deflated_sharpe returned ok but no prob: keys={list(dsr_res)}")
        g1 = p_better >= 0.90
        g2 = abs(ddD) <= 1.5 * abs(ddA)
        g3 = (dsr or 0) >= 0.95
        out["PREREG"] = {
            "gate_1_bootstrap_p_D_beats_A": round(p_better, 4), "gate_1_pass": g1,
            "gate_2_maxdd_D_vs_1.5x_A": f"{ddD} vs {round(1.5*ddA,4)}", "gate_2_pass": g2,
            "gate_3_deflated_sharpe": round(dsr, 4) if dsr else None, "gate_3_pass": g3,
            "gate_3_detail": dsr_res, "trial_sharpes_period": [round(t, 4) for t in trials],
            "VERDICT": "PASS" if (g1 and g2 and g3) else "KILL — construction lever declared dead",
        }
    out["series"] = ser
    print(json.dumps({k: v for k, v in out.items() if k != "series"}, indent=2, default=str))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=2, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
