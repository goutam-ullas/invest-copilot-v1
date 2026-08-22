"""Persist every robustness table the report cites, so no number is transcribed by hand."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

import backtest as B
import indicators as I
import suite_ra as S
import synth
import walkforward as W
import wf_robustness as R

panel = synth.build(verbose=False)
rf = synth.rf_daily(panel.index)
feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])
sigs = pd.read_csv(W.OUT / "wf_signals.csv", index_col=0, parse_dates=True)   # train 10y / step 2y

# --- selection metric
rows = []
for m in ("sharpe", "sortino", "calmar"):
    sg = R.build(panel, rf, feats, 10, 2, metric=m)
    rows.append(R.evaluate(sg, panel, rf, label=f"select on {m}")[0])
pd.DataFrame(rows).to_csv(W.OUT / "wfr_metric.csv", index=False)

# --- costs
rows = [R.evaluate(sigs, panel, rf, cost=c, label=f"{c:g}bp")[0] for c in (0.0, 5.0, 10.0, 20.0, 50.0)]
pd.DataFrame(rows).to_csv(W.OUT / "wfr_costs.csv", index=False)

# --- sub-periods, portfolio vs index
_, res = R.evaluate(sigs, panel, rf)
rows = []
for lab, a, b in [("1981-1999", "1981-01-01", "1999-12-31"),
                  ("2000-2009 (dot-com + GFC)", "2000-01-01", "2009-12-31"),
                  ("2010-2026 (real fund prices)", "2010-02-12", None),
                  ("2020-2026", "2020-01-01", None)]:
    r = res["ret"].loc[a:b]
    p = W.stats(r, rf, lab)
    i = W.stats(panel["r_idx"].reindex(r.index), rf, lab)
    rows.append({"period": lab, "p_cagr": p["cagr"], "p_vol": p["vol"], "p_sharpe": p["sharpe"],
                 "p_dd": p["max_dd"], "i_cagr": i["cagr"], "i_vol": i["vol"],
                 "i_sharpe": i["sharpe"], "i_dd": i["max_dd"]})
pd.DataFrame(rows).to_csv(W.OUT / "wfr_subperiods.csv", index=False)

# --- 6-of-10 subsets
rng = np.random.default_rng(11)
names = list(S.REGISTRY)
sh = np.array([R.evaluate(sigs[list(rng.choice(names, 6, replace=False))], panel, rf)[0]["sharpe"]
               for _ in range(200)])
full = R.evaluate(sigs, panel, rf)[0]["sharpe"]
json.dump({"n": 200, "min": float(sh.min()), "p05": float(np.percentile(sh, 5)),
           "median": float(np.median(sh)), "max": float(sh.max()),
           "all_ten": float(full), "pct_above_060": float((sh > 0.60).mean())},
          open(W.OUT / "wfr_subsets.json", "w"), indent=2)

# --- turnover / exposure profile of the shipped book
p = W.portfolio(sigs, panel, rf, 0.15)
sl = slice(sigs.index[0], None)
r2 = B.run(p.loc[sl], panel.loc[sl], rf.loc[sl])
json.dump({"mean_abs_weight": float(r2["pos"].abs().mean()),
           "pct_in_cash": float((r2["pos"].abs() < 0.01).mean()),
           "pct_long": float((r2["pos"] > 0).mean()),
           "pct_short": float((r2["pos"] < 0).mean()),
           "turnover_yr": float(r2["turnover"].sum() / ((r2.index[-1]-r2.index[0]).days/365.25)),
           "max_weight": float(r2["pos"].abs().max()),
           "start": str(r2.index[0].date()), "end": str(r2.index[-1].date())},
          open(W.OUT / "wfr_exposure.json", "w"), indent=2)

print("wrote wfr_metric / wfr_costs / wfr_subperiods / wfr_subsets / wfr_exposure")
print(json.load(open(W.OUT / "wfr_exposure.json")))
