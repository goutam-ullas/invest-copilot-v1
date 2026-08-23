"""Robustness battery: parameter sweeps, cost sensitivity, sub-period stability,
a multiple-testing haircut, and the equal-weight blend of the suite.

Ten strategies were tested, so the best Sharpe among them is biased upward by
selection alone. The bootstrap below measures how big that bias is.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import numpy as np
import pandas as pd

import backtest as B
import helpers as H
import indicators as I
import strategies as S
import synth

OUT = Path(__file__).resolve().parent / "out"
pd.set_option("display.width", 200, "display.max_columns", 30)

SWEEPS = {
    "S01 MA cross + deadband":     {"band": [0.0, 0.005, 0.01, 0.02, 0.03]},
    "S02 ROC asymmetric":          {"long_thr": [0.0, 0.02, 0.05], "short_thr": [-0.04, -0.08, -0.12]},
    "S03 Velocity + acceleration": {"acc_floor": [-1.0, -0.5, -0.25, 0.0], "hold": [1, 5, 10]},
    "S04 Multi-horizon ROC vote":  {"min_agree": [0.25, 0.5, 0.75, 1.0]},
    "S05 Trend + accel guard":     {"acc_exit": [-1.0, -0.6, -0.35, -0.15], "hold": [1, 5, 10]},
    "S06 Z-score reversion (raw)": {"entry": [1.0, 1.5, 2.0, 2.5], "exit_z": [0.0, 0.5, 1.0]},
    "S07 ROC(3) shock fade":       {"thr": [0.02, 0.04, 0.06], "hold": [1, 3, 5, 10]},
    "S08 Reversion within trend":  {"entry": [0.5, 1.0, 1.5, 2.0], "max_hold": [5, 10, 20]},
    "S09 Hybrid trend+reversion":  {"base_w": [0.5, 0.7, 0.9], "entry": [1.0, 1.5, 2.0]},
    "S10 Vol-targeted trend":      {"target": [0.20, 0.25, 0.30, 0.35, 0.45, 0.60]},
}


def sweep(panel, rf, feats):
    rows = []
    for name, (fn, kind) in S.REGISTRY.items():
        grid = SWEEPS.get(name, {})
        keys = list(grid)
        combos = list(itertools.product(*[grid[k] for k in keys])) or [()]
        stats = []
        for c in combos:
            kw = dict(zip(keys, c))
            m = B.metrics(B.run(fn(feats, **kw), panel, rf), rf)
            stats.append((kw, m["sharpe"], m["cagr"], m["max_dd"]))
        sh = np.array([s[1] for s in stats])
        base = B.metrics(B.run(fn(feats), panel, rf), rf)
        rows.append({
            "strategy": name, "kind": kind, "n_variants": len(stats),
            "sharpe_default": base["sharpe"],
            "sharpe_median": float(np.median(sh)),
            "sharpe_min": float(sh.min()), "sharpe_max": float(sh.max()),
            "pct_variants_positive": float((sh > 0).mean()),
            "default_is_best": bool(abs(base["sharpe"] - sh.max()) < 1e-9),
        })
    return pd.DataFrame(rows).sort_values("sharpe_median", ascending=False)


def cost_sensitivity(panel, rf, feats, levels=(0.0, 5.0, 10.0, 20.0, 50.0)):
    rows = []
    for name, (fn, _) in S.REGISTRY.items():
        sig = fn(feats)
        row = {"strategy": name}
        for c in levels:
            row[f"{c:g}bp"] = B.metrics(B.run(sig, panel, rf, cost_bps=c), rf)["cagr"]
        rows.append(row)
    return pd.DataFrame(rows).set_index("strategy")


def blend(panel, rf, feats, members=None):
    """Equal-weight average of the member signals -- one book, not ten."""
    members = members or list(S.REGISTRY)
    sigs = [S.REGISTRY[m][0](feats).reindex(panel.index).fillna(0.0) for m in members]
    return pd.concat(sigs, axis=1).mean(axis=1).clip(-1, 1)


def multiple_testing(panel, rf, feats, n_boot=400, seed=7):
    """How high a Sharpe do 10 RANDOM rules of the same shape reach by luck?

    Each draw keeps the realised position *sizes* of a real strategy but randomises
    the direction in blocks, preserving turnover and holding periods. The 95th
    percentile of the best-of-10 is the bar a genuine edge has to clear.
    """
    rng = np.random.default_rng(seed)
    template = S.REGISTRY["S10 Vol-targeted trend"][0](feats).reindex(panel.index).fillna(0.0)
    mag = template.abs().to_numpy()
    n = len(mag)
    block = 63
    best = []
    for _ in range(n_boot):
        sharpes = []
        for _ in range(10):
            signs = np.repeat(rng.choice([-1.0, 1.0], size=n // block + 1), block)[:n]
            m = B.metrics(B.run(pd.Series(mag * signs, index=panel.index), panel, rf), rf)
            sharpes.append(m["sharpe"])
        best.append(max(sharpes))
    return np.array(best)


def main():
    panel = synth.build(verbose=False)
    rf = synth.rf_daily(panel.index)
    feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])

    print("=" * 118)
    print("PARAMETER SWEEP -- full sample. 'sharpe_median' is what you get from a")
    print("randomly-chosen parameter set; a big gap to sharpe_max means the default was lucky.")
    print("=" * 118)
    sw = sweep(panel, rf, feats)
    print(sw.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    sw.to_csv(OUT / "robustness_param_sweep.csv", index=False)

    print("\n" + "=" * 118)
    print("COST SENSITIVITY -- CAGR at increasing one-way cost (bp of traded notional)")
    print("=" * 118)
    cs = cost_sensitivity(panel, rf, feats)
    print((cs * 100).to_string(float_format=lambda v: f"{v:.1f}%"))
    cs.to_csv(OUT / "robustness_costs.csv")

    print("\n" + "=" * 118)
    print("IN-SAMPLE / OUT-OF-SAMPLE SPLIT")
    print("=" * 118)
    rows = []
    for name, (fn, _) in S.REGISTRY.items():
        sig = fn(feats)
        i_s = B.metrics(B.run(sig.loc[:"1999-12-31"], panel.loc[:"1999-12-31"],
                              rf.loc[:"1999-12-31"]), rf, name)
        o_s = B.metrics(B.run(sig.loc["2000-01-01":], panel.loc["2000-01-01":],
                              rf.loc["2000-01-01":]), rf, name)
        rows.append({"strategy": name, "IS_sharpe_71_99": i_s["sharpe"],
                     "OOS_sharpe_00_26": o_s["sharpe"],
                     "IS_cagr": i_s["cagr"], "OOS_cagr": o_s["cagr"],
                     "decay": o_s["sharpe"] - i_s["sharpe"]})
    oos = pd.DataFrame(rows).sort_values("OOS_sharpe_00_26", ascending=False)
    print(oos.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    oos.to_csv(OUT / "robustness_is_oos.csv", index=False)

    print("\n" + "=" * 118)
    print("BLEND -- equal-weight combination of all ten signals as a single book")
    print("=" * 118)
    bl = blend(panel, rf, feats)
    for label, sl in [("full 1971-2026", slice(None)), ("2000-2009", slice("2000-01-01", "2009-12-31")),
                      ("2010-2026", slice("2010-02-12", None))]:
        m = B.metrics(B.run(bl.loc[sl], panel.loc[sl], rf.loc[sl]), rf, f"Blend {label}")
        print(f"  {label:16s} total x{m['total_x']:>12,.4g}  CAGR {m['cagr']*100:6.1f}%  "
              f"vol {m['vol']*100:5.1f}%  Sharpe {m['sharpe']:5.2f}  maxDD {m['max_dd']*100:6.1f}%  "
              f"turnover/yr {m['turnover_yr']:.1f}")

    print("\n" + "=" * 118)
    print("MULTIPLE-TESTING HAIRCUT -- best-of-10 Sharpe from randomised direction")
    print("=" * 118)
    best = multiple_testing(panel, rf, feats)
    real_best = max(B.metrics(B.run(fn(feats), panel, rf), rf)["sharpe"]
                    for fn, _ in S.REGISTRY.values())
    print(f"  random best-of-10 Sharpe: mean {best.mean():.3f}  p95 {np.percentile(best,95):.3f}  "
          f"max {best.max():.3f}   (n={len(best)} draws)")
    print(f"  actual best strategy Sharpe: {real_best:.3f}")
    print(f"  => {'CLEARS' if real_best > np.percentile(best,95) else 'DOES NOT CLEAR'} the 95th-pct luck bar")
    json.dump({"random_best_p95": float(np.percentile(best, 95)),
               "random_best_mean": float(best.mean()),
               "actual_best_sharpe": float(real_best)},
              open(OUT / "robustness_multiple_testing.json", "w"), indent=2)


if __name__ == "__main__":
    main()
