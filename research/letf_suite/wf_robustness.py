"""Stress the walk-forward result. If the answer moves when the harness moves, it is
an artefact of the harness rather than a property of the strategies.

Tested: training-window length, re-optimisation frequency, the metric used to pick
parameters, trading costs, sub-period stability, and whether the portfolio depends on
the particular ten rules chosen.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import backtest as B
import indicators as I
import suite_ra as S
import synth
import walkforward as W

OUT = W.OUT
TARGET = 0.15
pd.set_option("display.width", 200)


def build(panel, rf, feats, train, step, metric="sharpe", cost=B.COST_BPS):
    """Walk-forward signals for all ten rules under one harness configuration."""
    cols = {}
    for name in S.REGISTRY:
        cs, sigs = W.precompute(name, feats)
        edges = W.wf_edges(panel.index, train, step)
        out = pd.Series(index=panel.index, dtype=float)
        for i in range(len(edges) - 1):
            t0, t1 = edges[i], edges[i + 1]
            tr = slice(t0 - pd.DateOffset(years=train), t0 - pd.Timedelta(days=1))
            best, bs = 0, -np.inf
            for j in range(len(cs)):
                res = B.run(sigs[j].loc[tr], panel.loc[tr], rf.loc[tr], cost)
                sc = _score(res, rf, metric)
                if sc > bs:
                    best, bs = j, sc
            out.loc[t0:t1 - pd.Timedelta(days=1)] = sigs[best].loc[t0:t1 - pd.Timedelta(days=1)]
        cols[name] = out
    return pd.DataFrame(cols).dropna(how="all")


def _score(res, rf, metric):
    r = res["ret"]
    if len(r) < 60 or r.std() == 0 or not np.isfinite(r.std()):
        return -np.inf
    if metric == "sharpe":
        return W._sharpe(r, rf)
    m = W.stats(r, rf, "")
    if metric == "calmar":
        return m["calmar"] if np.isfinite(m["calmar"]) else -np.inf
    if metric == "sortino":
        return m["sortino"] if np.isfinite(m["sortino"]) else -np.inf
    raise ValueError(metric)


def evaluate(sigs, panel, rf, target=TARGET, cost=B.COST_BPS, label=""):
    p = W.portfolio(sigs, panel, rf, target)
    sl = slice(sigs.index[0], None)
    res = B.run(p.loc[sl], panel.loc[sl], rf.loc[sl], cost)
    st = W.stats(res["ret"], rf, label)
    st["turnover_yr"] = res["turnover"].sum() / st["years"]
    return st, res


def fmt(d, cols=None):
    d = d.copy()
    for c in ("cagr", "vol", "max_dd"):
        if c in d:
            d[c] = (d[c] * 100).map(lambda v: f"{v:.1f}%")
    for c in ("sharpe", "sortino", "calmar", "ulcer", "turnover_yr"):
        if c in d:
            d[c] = d[c].map(lambda v: f"{v:.2f}")
    if "total_x" in d:
        d["total_x"] = d["total_x"].map(lambda v: f"{v:,.4g}")
    return d[cols] if cols else d


def main():
    panel = synth.build(verbose=False)
    rf = synth.rf_daily(panel.index)
    feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])
    C = ["strategy", "total_x", "cagr", "vol", "sharpe", "sortino", "calmar", "max_dd", "turnover_yr"]

    print("=" * 120)
    print("A. HARNESS SENSITIVITY -- training window x re-optimisation step, portfolio @15% vol")
    print("=" * 120)
    rows, base_sigs = [], None
    for train in (8, 10, 15):
        for step in (1, 2, 3):
            sg = build(panel, rf, feats, train, step)
            if (train, step) == (10, 2):
                base_sigs = sg
            st, _ = evaluate(sg, panel, rf, label=f"train {train}y / step {step}y")
            rows.append(st)
    h = pd.DataFrame(rows)
    print(fmt(h, C).to_string(index=False))
    print(f"\n  Sharpe across 9 harness configs: min {h.sharpe.min():.2f}  "
          f"median {h.sharpe.median():.2f}  max {h.sharpe.max():.2f}")
    h.to_csv(OUT / "wfr_harness.csv", index=False)

    print("\n" + "=" * 120)
    print("B. SELECTION METRIC -- what the optimiser maximises on the training window")
    print("=" * 120)
    rows = []
    for m in ("sharpe", "sortino", "calmar"):
        sg = build(panel, rf, feats, 10, 2, metric=m)
        st, _ = evaluate(sg, panel, rf, label=f"select on {m}")
        rows.append(st)
    print(fmt(pd.DataFrame(rows), C).to_string(index=False))

    print("\n" + "=" * 120)
    print("C. COSTS -- one-way basis points on traded notional")
    print("=" * 120)
    rows = []
    for c in (0.0, 5.0, 10.0, 20.0, 50.0):
        st, _ = evaluate(base_sigs, panel, rf, cost=c, label=f"{c:g}bp one-way")
        rows.append(st)
    print(fmt(pd.DataFrame(rows), C).to_string(index=False))

    print("\n" + "=" * 120)
    print("D. SUB-PERIODS -- the portfolio in each regime")
    print("=" * 120)
    _, res = evaluate(base_sigs, panel, rf, label="")
    rows = []
    for lab, a, b in [("1981-1999", "1981-01-01", "1999-12-31"),
                      ("2000-2009 dot-com + GFC", "2000-01-01", "2009-12-31"),
                      ("2010-2026 REAL fund prices", "2010-02-12", None),
                      ("2020-2026", "2020-01-01", None)]:
        r = res["ret"].loc[a:b]
        st = W.stats(r, rf, lab)
        ix = W.stats(panel["r_idx"].reindex(r.index), rf, f"   index 1x, {lab}")
        rows += [st, ix]
    print(fmt(pd.DataFrame(rows), ["strategy", "total_x", "cagr", "vol", "sharpe",
                                   "sortino", "calmar", "max_dd"]).to_string(index=False))

    print("\n" + "=" * 120)
    print("E. DOES IT DEPEND ON THESE TEN RULES? -- 200 random 6-of-10 subsets")
    print("=" * 120)
    rng = np.random.default_rng(11)
    names = list(S.REGISTRY)
    sh = []
    for _ in range(200):
        pick = list(rng.choice(names, size=6, replace=False))
        st, _ = evaluate(base_sigs[pick], panel, rf, label="")
        sh.append(st["sharpe"])
    sh = np.array(sh)
    full = evaluate(base_sigs, panel, rf, label="")[0]["sharpe"]
    print(f"  random 6-of-10 subsets: min {sh.min():.2f}  p05 {np.percentile(sh,5):.2f}  "
          f"median {np.median(sh):.2f}  max {sh.max():.2f}")
    print(f"  all ten together:       {full:.2f}")
    print(f"  => {(sh > 0.6).mean()*100:.0f}% of random subsets still exceed Sharpe 0.60")

    print("\n" + "=" * 120)
    print("F. VOLATILITY TARGET -- the risk dial, not an optimisation")
    print("=" * 120)
    rows = [evaluate(base_sigs, panel, rf, target=t, label=("unsized" if t is None else f"target {t:.0%}"))[0]
            for t in (None, 0.10, 0.12, 0.15, 0.20, 0.25, 0.30)]
    print(fmt(pd.DataFrame(rows), C).to_string(index=False))


if __name__ == "__main__":
    main()
