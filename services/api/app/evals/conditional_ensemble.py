# app/evals/conditional_ensemble.py
"""Sprint 1 — CONDITIONAL ensemble tests (deterministic, PIT, held-out, zero LLM).

The two cleanest structural results this session:
  * SIZE/COVERAGE MIRROR — momentum works in under-arbitraged (low-coverage/small)
    names; fundamentals/revisions work in arbitraged (high-coverage/mega) names and
    REVERSE in mid-caps. Pooling averaged these to ~0 and hid the structure.
  * MOMENTUM is CONDITIONAL — "junk momentum reverses, quality momentum persists."

H1 — COVERAGE-CONDITIONED BLEND: signals are neutralized to {sector, size, beta}
(so size itself is controlled), then coverage MODULATES the mom/fundamental mix via
an interaction model fit on the TRAIN period only. Test: does the conditioned blend
beat momentum-alone AND the unconditional blend on the HELD-OUT period?

H5 — QUALITY-GATED MOMENTUM: momentum interacted with the quality composite. Test:
does quality-gated momentum beat raw momentum within-sector?

Conditioner = coverage (analyst count) + log(market_cap) — STATIONARY (cross-sectional
within each anchor), unlike regime (few episodes). Held-out split: fit on anchors
< TRAIN_END, evaluate on anchors >= TRAIN_END. Judged on net Sharpe + decile spread +
sn_ic with MDE, decomposed by size bucket, never pooled. Reuses within_sector_v2.assemble.

    python -m app.evals.conditional_ensemble
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Any

from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import within_sector_v2 as wv2

HORIZONS = (90, 180, 365)
TRAIN_END = "2024-01-01"      # train anchors < this; test >=
RIDGE_ALPHA = 5.0


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _znorm(d: dict[str, float]) -> dict[str, float]:
    vals = [v for v in d.values() if _finite(v)]
    if len(vals) < 3:
        return {}
    m = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1.0
    return {k: (v - m) / sd for k, v in d.items() if _finite(v)}


def _ridge(X, y, alpha):
    import numpy as np
    A = np.array(X, dtype=float)
    yv = np.array(y, dtype=float)
    mu = A.mean(axis=0)
    sd = A.std(axis=0)
    sd[sd == 0] = 1.0
    As = (A - mu) / sd
    ybar = yv.mean()
    p = As.shape[1]
    coef = np.linalg.solve(As.T @ As + alpha * np.eye(p), As.T @ (yv - ybar))
    return (mu, sd, ybar, coef)


def _predict(model, x):
    import numpy as np
    mu, sd, ybar, coef = model
    xs = (np.array(x, dtype=float) - mu) / sd
    return float(ybar + xs @ coef)


def _build(anchor_cells, group_key="sector"):
    """Per anchor: size/beta/sector-neutral mom & fund & qual + standardized coverage.
    Returns list of feature dicts, one per (symbol, anchor) with all present."""
    feats = []
    for anc, cells in anchor_cells.items():
        groups = {c["symbol"]: c[group_key] for c in cells}
        logmc = {c["symbol"]: math.log(c["mktcap"]) for c in cells if c.get("mktcap") and c["mktcap"] > 0}
        beta = {c["symbol"]: c["beta"] for c in cells if _finite(c.get("beta"))}
        mom = {c["symbol"]: c["raw"]["raw_mom"] for c in cells if _finite(c["raw"]["raw_mom"])}
        fund = {c["symbol"]: c.get("fund_orth") for c in cells if _finite(c.get("fund_orth"))}
        qual = {c["symbol"]: c.get("quality_composite") for c in cells if _finite(c.get("quality_composite"))}
        cov = {c["symbol"]: c.get("coverage") for c in cells if _finite(c.get("coverage"))}
        # neutralize signals to {sector, size, beta}
        mom_n = wv2._residualize(mom, groups, logmc, beta)
        fund_n = wv2._residualize(fund, groups, logmc, beta)
        qual_n = wv2._residualize(qual, groups, logmc, beta)
        # coverage conditioner: analyst count + log-mktcap, standardized within anchor
        cov_raw = {s: (cov.get(s, 0.0) + (logmc.get(s, 0.0))) for s in cov if s in logmc}
        cov_z = _znorm(cov_raw)
        meta = {c["symbol"]: c for c in cells}
        for s in mom_n:
            c = meta[s]
            feats.append({
                "symbol": s, "anchor": anc, "sector": c["sector"], "mktcap": c.get("mktcap"),
                "mom": mom_n[s], "fund": fund_n.get(s), "qual": qual_n.get(s), "cov": cov_z.get(s),
                "realized": c["realized"],
            })
    return feats


def _rows(feats, signal_key, h, cell_filter=None):
    out = []
    for f in feats:
        if cell_filter and not cell_filter(f):
            continue
        v = f.get(signal_key)
        r = f["realized"].get(h)
        if not _finite(v) or r is None:
            continue
        out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                    "sector": f["sector"], "implied_return": v, "realized_return": r})
    return out


def _slim(o):
    if not o.get("ok"):
        return {"ok": False}
    lsn = o["long_short_net"]
    return {"sharpe": round(lsn["sharpe"], 3) if lsn.get("sharpe") is not None else None,
            "n_reb": o["n_rebalances"]}


def run(*, symbols=None, sector_map=None, anchors=None, region="us", n_boot=300):
    anchor_cells, symbols, sector_map, _v, _va = wv2.assemble(
        symbols=symbols, sector_map=sector_map, anchors=anchors, region=region)
    feats = _build(anchor_cells)
    # only cells with mom + fund + cov present (the conditionable universe)
    feats = [f for f in feats if _finite(f["mom"]) and _finite(f["fund"]) and _finite(f["cov"])]
    train = [f for f in feats if f["anchor"] < TRAIN_END]
    test = [f for f in feats if f["anchor"] >= TRAIN_END]

    out: dict[str, Any] = {"n_feats": len(feats), "n_train": len(train), "n_test": len(test),
                           "train_end": TRAIN_END, "by_horizon": {}}
    for h in HORIZONS:
        # ---- H1: fit coverage-interaction on TRAIN, predict conditioned blend ----
        trX, trY = [], []
        for f in train:
            r = f["realized"].get(h)
            if r is None:
                continue
            trX.append([f["mom"], f["fund"], f["mom"] * f["cov"], f["fund"] * f["cov"]])
            trY.append(r)
        model = _ridge(trX, trY, RIDGE_ALPHA) if len(trY) >= 100 else None
        for f in feats:
            f["_blend_uncond"] = f["mom"] + f["fund"]
            f["_blend_cond"] = (_predict(model, [f["mom"], f["fund"], f["mom"] * f["cov"],
                                                 f["fund"] * f["cov"]]) if model else None)
            # H5: quality-gated momentum — momentum scaled up in high-quality names
            f["_qmom"] = f["mom"] * (1.0 + max(-1.0, min(1.0, f["qual"]))) if _finite(f["qual"]) else None

        def ev(key, cf=None):
            rows = _rows(test, key, h, cf)
            return {"n": len(rows), "port": _slim(pm.evaluate(rows, horizon=h, sector_neutral=True)),
                    "sn_ic": round(fs.sn_ic(rows) or 0, 4), "rows": rows}
        E = {k: ev(k) for k in ("mom", "fund", "_blend_uncond", "_blend_cond", "_qmom")}

        def paired(a, b):
            pd = fs.paired_diff(E[a]["rows"], E[b]["rows"], "sn_ic", n_boot=n_boot)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": pd["bootstrap_p_two_sided"], "sig": pd["significant_5pct"],
                    "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
        # size-bucket decomposition (test) for the conditioned blend vs mom
        med = sorted([f["mktcap"] for f in test if f.get("mktcap")]) or [0]
        med = med[len(med) // 2]
        big = lambda f: (f.get("mktcap") or 0) >= med
        small = lambda f: (f.get("mktcap") or 0) < med
        out["by_horizon"][h] = {
            "table": {k: {"sn_ic": E[k]["sn_ic"], "sharpe": E[k]["port"].get("sharpe"), "n": E[k]["n"]}
                      for k in E},
            "H1_cond_vs_mom": paired("_blend_cond", "mom"),
            "H1_cond_vs_uncond": paired("_blend_cond", "_blend_uncond"),
            "H5_qmom_vs_mom": paired("_qmom", "mom"),
            "size_split": {
                "cond_vs_mom_BIG": {"cond_ic": round(fs.sn_ic(_rows(test, "_blend_cond", h, big)) or 0, 4),
                                    "mom_ic": round(fs.sn_ic(_rows(test, "mom", h, big)) or 0, 4)},
                "cond_vs_mom_SMALL": {"cond_ic": round(fs.sn_ic(_rows(test, "_blend_cond", h, small)) or 0, 4),
                                      "mom_ic": round(fs.sn_ic(_rows(test, "mom", h, small)) or 0, 4)},
            },
        }
    return out


def _summary(o):
    lines = [f"n_test={o['n_test']} (train<{o['train_end']})"]
    for h, d in o["by_horizon"].items():
        t = d["table"]
        lines.append(
            f"[{h}d] mom sh={t['mom']['sharpe']} ic={t['mom']['sn_ic']} | cond sh={t['_blend_cond']['sharpe']} "
            f"ic={t['_blend_cond']['sn_ic']} | qmom ic={t['_qmom']['sn_ic']} || "
            f"H1 cond-vs-mom {d['H1_cond_vs_mom']['diff']} (p={d['H1_cond_vs_mom']['p']}, "
            f"above_mde={d['H1_cond_vs_mom']['above_mde']}); H5 qmom-vs-mom {d['H5_qmom_vs_mom']['diff']} "
            f"(above_mde={d['H5_qmom_vs_mom']['above_mde']})")
    return " || ".join(lines)


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n" + _summary(res))
