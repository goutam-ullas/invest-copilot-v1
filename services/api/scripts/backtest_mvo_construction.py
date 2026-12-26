"""Does the transfer-coefficient lift convert to RETURN? The A/B the TC number cannot answer.

`scripts/measure_transfer_coefficient.py` established that MVO raises TC from 0.361 to 0.664 (1.84x)
on this book. Per the plan, that is the DIAGNOSTIC that the optimiser is wired correctly — it is not
a result. `IR = IC x sqrt(BR) x TC` holds at constant IC and constant risk, and neither is
guaranteed: MVO concentrates into names the risk model likes, which can quietly change WHICH names
carry the signal, and it changes the book's volatility.

So this runs both constructions over identical anchors, on identical data, with identical treatment
of everything that is not construction:

  * the same F2 policy (realized returns NOT winsorized)
  * the same F4 borrow model and hard-to-borrow EXCLUSION on the short leg
  * the same F9 per-instrument cost on Sigma|dw|
  * the same gross (2.0: 1 long, 1 short), so a return difference is not a leverage difference

and reports Sharpe, annualised mean, and the realised TC for each. Everything is computed from the
same `cells` object, so a difference cannot come from a different universe or a different vintage.

    python scripts/backtest_mvo_construction.py --lo 2015-01
    python scripts/backtest_mvo_construction.py --lo 2015-01 --book long_only
"""
from __future__ import annotations

import argparse
import json
import math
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


def _stats(series: dict) -> dict:
    """Monthly net returns -> annualised stats. 12 periods/yr (FWD_DAYS ~ 21 trading days)."""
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
            "max_dd": round(mdd, 4), "cum": round(cum, 4)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lo", default="2015-01")
    ap.add_argument("--hi", default=None)
    ap.add_argument("--book", default="ls", choices=["ls", "long_only"])
    ap.add_argument("--theta", type=float, default=1.0)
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
    from app.evals.risk_model import RiskModel, estimate
    from app.evals.mvo import book_weights_mvo
    from app.db import get_engine

    flib.HORIZONS = (FWD_DAYS,)
    anchors = _monthly_anchors(args.lo, args.hi or date.today().isoformat()[:7])
    print(f"anchors {anchors[0]}..{anchors[-1]} (n={len(anchors)}) book={args.book} "
          f"theta={args.theta}", flush=True)

    eng = get_engine()
    det_t: dict = {}      # tercile: {anchor: {"w":..., "ret":..., "shorts":...}}
    det_m: dict = {}      # mvo
    tc_t, tc_m, skipped = [], [], []
    chars_by_anchor: dict = {}
    bench_by_anchor: dict = {}
    prev_anchor: str | None = None
    t0 = time.time()

    for i in range(0, len(anchors), args.chunk):
        chunk = anchors[i:i + args.chunk]
        cells = build(chunk, with_vol=False)
        _score_factors(cells)
        _add_blends(cells)
        for a in chunk:
            bysec, sectors, chars, rets = defaultdict(list), {}, {}, {}
            for r in cells.get(a, []):
                v, rr = r.get(f"_z_{QV_SIG}"), r["realized"].get(FWD_DAYS)
                if _finite(v) and rr is not None:
                    bysec[r["sector"]].append((v, rr, r["ticker"]))
                    sectors[r["ticker"]] = r["sector"]
                    chars[r["ticker"]] = (r.get("_px"), r.get("_mktcap"))
                    rets[r["ticker"]] = rr
            if not bysec:
                continue
            chars_by_anchor[a] = chars

            # F4: observed shortability where SEC FTD covers the anchor, proxy elsewhere -- computed
            # ONCE and applied to BOTH constructions, so the short universes are identical.
            ftd_ok = bc.has_ftd_coverage(a)
            ftd = None
            if ftd_ok:
                with eng.connect() as c:
                    ftd = bc.ftd_htb_symbols(c, a)

            # ---- construction A: the production within-sector tercile -------------------------
            # For book="long_only" this must be a LONG-ONLY tercile measured as ACTIVE return vs the
            # sector-matched universe -- NOT the L/S book. Comparing a market-neutral baseline to a
            # beta-carrying long-only book made MVO look +9.93%/yr better (t=2.49) when the entire
            # difference was equity beta; the -57.9% max drawdown was 2008, not construction.
            sec_ls, wmap, shorts_all = [], {}, set()
            alpha = {}
            lo_w, bench_w = {}, {}
            for _s, arr in bysec.items():
                if len(arr) < 12:
                    continue
                b = rz.clip_bounds([x[1] for x in arr], WINSOR)
                if b:
                    arr = [(v, rz.clip(rr, b), sym) for v, rr, sym in arr]
                arr.sort(key=lambda x: x[0])
                k = max(1, int(len(arr) * TERCILE))
                for v, _rr, sym in arr:
                    alpha[sym] = v
                longs, shorts = arr[-k:], arr[:k]
                # long-only leg: top tercile, and an equal-weight benchmark over the SAME sector
                # cross-section, so the difference is active return and carries no market beta.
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
                    shorts_all.add(x[2])
            if not sec_ls or len(alpha) < 50:
                continue
            nsec = len(sec_ls)
            if args.book == "long_only":
                nl = len(sec_ls)
                # Non-held names must appear at weight ZERO, not be absent. transfer_coefficient()
                # intersects its two dicts, so a book containing only its holdings gets its TC
                # measured over the top tercile ALONE -- where every weight is equal by construction,
                # giving a spurious ~0.02. Returns are unaffected (absent == 0 contribution); only
                # the TC statistic was wrong.
                w_t = {t: 0.0 for t in alpha}
                for t, w in lo_w.items():
                    w_t[t] = w / nl
                bw = {t: w / nl for t, w in bench_w.items()}
                det_t[a] = {"w": w_t, "bench_w": bw, "shorts": set(),
                            "ret": (sum(w_t[s] * rets[s] for s in w_t if s in rets)
                                    - sum(bw[s] * rets[s] for s in bw if s in rets))}
                bench_by_anchor[a] = bw
            else:
                w_t = {t: w / nsec for t, w in wmap.items()}
                det_t[a] = {"w": w_t, "ret": sum(sec_ls) / nsec, "shorts": shorts_all}
            tc_t.append(RiskModel.transfer_coefficient(alpha, w_t))

            # ---- construction B: MVO on the SAME alpha, SAME excluded shorts -------------------
            with eng.connect() as c:
                rm = estimate(c, a, list(alpha), sectors)
            if rm is None:
                skipped.append(a)
                continue
            # Drop hard-to-borrow names from the MVO universe too. Feeding them in and letting the
            # optimiser short them would hand MVO an edge the tercile book is explicitly denied.
            a_mvo = {s: v for s, v in alpha.items()
                     if not bc.hard_to_borrow_at(s, *(chars.get(s) or (None, None)),
                                                 ftd, ftd_available=ftd_ok)} \
                if BORROW_EXCLUDE_HTB else dict(alpha)
            w_m, d = book_weights_mvo(a_mvo, sectors, rm, book_type=args.book,
                                      risk_weight=args.theta,
                                      prev=(det_m.get(prev_anchor) or {}).get("w"),
                                      return_diagnostics=True)
            if not d.get("ok") or not w_m:
                skipped.append(a)
                continue
            # gross 1 -> gross 2, so both books carry 1 long + 1 short and a return difference is
            # not a leverage difference.
            scale = 2.0 if args.book != "long_only" else 1.0
            w_m = {s: v * scale for s, v in w_m.items()}
            gross_ret = sum(w_m[s] * rets[s] for s in w_m if s in rets)
            if args.book == "long_only":
                # SAME benchmark as construction A, so both are active returns on one basis.
                bw = bench_by_anchor.get(a, {})
                gross_ret -= sum(bw[s] * rets[s] for s in bw if s in rets)
            det_m[a] = {"w": w_m, "ret": gross_ret,
                        "shorts": {s for s, v in w_m.items() if v < 0}}
            tc_m.append(d["tc"])
            prev_anchor = a

        del cells
        print(f"  ..{chunk[-1]}  t={time.time()-t0:.0f}s  n_t={len(det_t)} n_m={len(det_m)}",
              flush=True)

    # ---- costs + borrow, applied identically to both -------------------------------------------
    def _net(det: dict) -> dict:
        anc = sorted(det)
        out = {}
        for j, a in enumerate(anc):
            c = cm.rebalance_cost(det[anc[j - 1]].get("w") if j > 0 else None,
                                  det[a]["w"], args.book)
            sh = {s: -v for s, v in det[a]["w"].items() if v < 0}
            tot = sum(sh.values())
            # Borrow is charged on the ACTUAL short weights, not an equal-weight assumption: MVO's
            # short leg is not equal-weighted, and charging it as if it were would flatter it.
            sw = {s: v / tot for s, v in sh.items()} if tot > 0 else {}
            borrow = bc.monthly_short_drag(sw, chars_by_anchor.get(a, {}),
                                           multiplier=BORROW_MULTIPLIER) if sw else 0.0
            out[a[:7]] = det[a]["ret"] - c - borrow
        return out

    s_t, s_m = _net(det_t), _net(det_m)
    common = sorted(set(s_t) & set(s_m))
    s_t = {k: s_t[k] for k in common}
    s_m = {k: s_m[k] for k in common}

    def _med(v):
        v = [x for x in v if x is not None]
        return round(sorted(v)[len(v) // 2], 4) if v else None

    out = {
        "book": args.book, "theta": args.theta,
        "span": f"{common[0]}..{common[-1]}" if common else None,
        "n_months": len(common), "n_skipped_anchors": len(skipped),
        "tc_tercile_median": _med(tc_t), "tc_mvo_median": _med(tc_m),
        "tercile": _stats(s_t), "mvo": _stats(s_m),
        "series_tercile": s_t, "series_mvo": s_m,
    }
    st, sm = out["tercile"].get("sharpe"), out["mvo"].get("sharpe")
    if st is not None and sm is not None:
        # A RATIO of Sharpes is only meaningful when both are positive: with the tercile book at
        # -1.16 and MVO at -0.11, "0.096" reads like MVO is 10x WORSE when it is in fact losing a
        # tenth as much. Report the difference, and say plainly when the sign makes a ratio invalid.
        out["sharpe_delta_mvo_minus_tercile"] = round(sm - st, 4)
        out["sharpe_ratio_mvo_over_tercile"] = (round(sm / st, 3) if st > 0 and sm > 0
                                                else "n/a (ratio undefined when a Sharpe is <= 0)")
    print(json.dumps({k: v for k, v in out.items() if not k.startswith("series_")}, indent=2))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=2)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
