"""Measure the TRANSFER COEFFICIENT of the CURRENT equity construction, on real anchors.

WHY THIS RUNS BEFORE THE OPTIMISER. `docs/forecasting/path-to-elite-sharpe-v1.md` claims the largest
available Sharpe gain is construction, not signal: `IR = IC x sqrt(BR) x TC`, with tercile sorts at
TC ~ 0.45-0.60 and mean-variance at ~0.80-0.90, i.e. a 1.4-1.8x multiplier. That is a CITED range,
not a measurement of this book. If the live construction already transfers 0.8, the optimiser is
worth roughly nothing here and Phase 2B should not be built. Measuring first is the cheap way to
find out — and it is the same mistake-shape this whole workstream keeps finding: a number quoted
from the literature and then treated as if it had been observed.

It also serves as the first end-to-end exercise of `risk_model.estimate` against the real panel,
which no synthetic guard can do.

    python scripts/measure_transfer_coefficient.py --anchors 12
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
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
    ap.add_argument("--anchors", type=int, default=12)
    ap.add_argument("--lo", default="2023-01")
    args = ap.parse_args()
    _ensure_env()

    from app.evals import factor_library as flib
    from app.evals.factor_library import build, _score_factors
    from app.evals.factor_blend import _add_blends
    from datetime import date
    from app.evals.qv_pod import QV_SIG, TERCILE, FWD_DAYS, _monthly_anchors
    from app.evals.deep_backbone import _finite
    from app.evals.risk_model import RiskModel, estimate
    from app.evals.mvo import book_weights_mvo
    from app.db import get_engine

    flib.HORIZONS = (FWD_DAYS,)
    anchors = _monthly_anchors(args.lo, date.today().isoformat()[:7])[-args.anchors:]
    print(f"anchors: {anchors[0]} .. {anchors[-1]}  (n={len(anchors)})", flush=True)

    eng = get_engine()
    rows = []
    cells = build(anchors, with_vol=False)
    _score_factors(cells)
    _add_blends(cells)

    for a in anchors:
        bysec, sectors = defaultdict(list), {}
        for r in cells.get(a, []):
            v = r.get(f"_z_{QV_SIG}")
            if _finite(v):
                bysec[r["sector"]].append((v, r["ticker"]))
                sectors[r["ticker"]] = r["sector"]
        if not bysec:
            continue

        # --- the construction that is actually in production: within-sector tercile, equal weight
        alpha, w_tercile = {}, {}
        for _s, arr in bysec.items():
            if len(arr) < 12:
                continue
            arr.sort(key=lambda x: x[0])
            k = max(1, int(len(arr) * TERCILE))
            for v, sym in arr:
                alpha[sym] = v
                w_tercile[sym] = 0.0
            for v, sym in arr[-k:]:
                w_tercile[sym] = 1.0 / k
            for v, sym in arr[:k]:
                w_tercile[sym] = -1.0 / k

        if len(alpha) < 50:
            continue

        # --- the ceiling: weights proportional to the (sector-demeaned) score itself. Not a
        # proposal -- it ignores risk and caps entirely. It is the TC=1 reference that says how much
        # the tercile step alone discards, separately from anything the risk model would add.
        w_prop = {}
        for _s, arr in bysec.items():
            if len(arr) < 12:
                continue
            mu = sum(v for v, _ in arr) / len(arr)
            for v, sym in arr:
                w_prop[sym] = v - mu

        tc_terc = RiskModel.transfer_coefficient(alpha, w_tercile)
        tc_prop = RiskModel.transfer_coefficient(alpha, w_prop)

        # --- and the risk model on the same cross-section
        rm_note, ex, vol_t, drift, n_drop = None, {}, None, None, None
        try:
            with eng.connect() as c:
                rm = estimate(c, a, list(alpha), sectors)
            if rm is None:
                rm_note = "not estimable"
            else:
                # THE RISK-MODEL UNIVERSE IS A SUBSET of the alpha universe: names without enough
                # PIT price history are dropped. Weighting on the full alpha set and then pricing
                # risk on the subset silently DELETES the dropped names' weights, so a construction
                # that is dollar-neutral by arithmetic acquires a net market bet (measured at +0.16
                # to +0.55 before this was handled). Any optimiser must be run on the INTERSECTION.
                cov = set(rm.symbols)
                n_drop = len(alpha) - len(cov & set(alpha))
                w_i = {s: v for s, v in w_tercile.items() if s in cov}
                net = sum(w_i.values())
                drift = round(net / max(1e-12, sum(abs(v) for v in w_i.values())), 4)
                # re-neutralise on the covered set, then scale to gross = 2 (1 long / 1 short) so
                # the vol is a book vol rather than the ~22x-levered per-sector +-1/k raw weights.
                if w_i:
                    adj = net / len(w_i)
                    w_i = {s: v - adj for s, v in w_i.items()}
                    g = sum(abs(v) for v in w_i.values()) or 1.0
                    w_i = {s: 2.0 * v / g for s, v in w_i.items()}
                vol_t = rm.vol(w_i)
                ex = rm.factor_exposures(w_i)
                rm_note = f"K={len(rm.factor_names)} N={len(rm.symbols)} T={rm.n_obs}"
        except Exception as e:  # noqa: BLE001
            rm_note = f"ERROR {e}"[:90]

        # --- MVO on the identical cross-section, across the risk-weight dial
        mvo_out = {}
        if rm is not None:
            for theta in (0.0, 0.5, 1.0):
                _w, _d = book_weights_mvo(alpha, sectors, rm, risk_weight=theta,
                                          return_diagnostics=True)
                if _d.get("ok"):
                    mvo_out[theta] = {"tc": _d["tc"], "vol": _d["vol_ann"],
                                      "n": _d["n_nonzero"]}

        rows.append({"anchor": a, "n": len(alpha), "tc_tercile": tc_terc, "tc_prop": tc_prop,
                     "book_vol_gross2": vol_t, "mkt_exposure": ex.get("market"),
                     "uncovered_names": n_drop, "net_drift_from_uncovered": drift,
                     "mvo": mvo_out, "risk_model": rm_note})
        m1 = mvo_out.get(1.0) or {}
        print(f"  {a}  n={len(alpha):>4}  TC(tercile)={tc_terc if tc_terc is None else round(tc_terc,3)}"
              f"  TC(mvo θ=1)={m1.get('tc')}  vol(mvo)={m1.get('vol')}"
              f"  TC(mvo θ=.5)={(mvo_out.get(0.5) or {}).get('tc')}"
              f"  uncovered={n_drop}  [{rm_note}]", flush=True)

    def _med(vals):
        vals = [v for v in vals if v is not None]
        return round(statistics.median(vals), 4) if vals else None

    tcs = [r["tc_tercile"] for r in rows if r["tc_tercile"] is not None]
    out = {
        "n_anchors": len(rows),
        "tc_tercile_median": _med(tcs),
        "tc_tercile_min": round(min(tcs), 4) if tcs else None,
        "tc_tercile_max": round(max(tcs), 4) if tcs else None,
        "risk_model_ok": sum(1 for r in rows if (r["risk_model"] or "").startswith("K=")),
    }
    for th in (0.0, 0.5, 1.0):
        out[f"tc_mvo_theta{th}_median"] = _med([(r["mvo"].get(th) or {}).get("tc") for r in rows])
        out[f"vol_mvo_theta{th}_median"] = _med([(r["mvo"].get(th) or {}).get("vol") for r in rows])
    if out["tc_tercile_median"] and out.get("tc_mvo_theta1.0_median"):
        out["tc_multiplier_theta1"] = round(out["tc_mvo_theta1.0_median"] / out["tc_tercile_median"], 3)
    if out["tc_tercile_median"] and out.get("tc_mvo_theta0.5_median"):
        out["tc_multiplier_theta0.5"] = round(out["tc_mvo_theta0.5_median"] / out["tc_tercile_median"], 3)
    out["detail"] = rows
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
