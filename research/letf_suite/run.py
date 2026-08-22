"""Main runner: builds the panel, backtests the suite, writes tables + charts."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import backtest as B
import benchmarks as BM
import indicators as I
import strategies as S
import synth

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)
pd.set_option("display.width", 220, "display.max_columns", 40)


def build_panel():
    panel = synth.build()
    rf_d = synth.rf_daily(panel.index)
    feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])
    return panel, rf_d, feats


def run_all(panel, rf_d, feats, start=None, end=None, cost_bps=B.COST_BPS):
    sl = slice(start, end)
    p, r = panel.loc[sl], rf_d.loc[sl]
    rows, curves = [], {}
    for name, (fn, kind) in S.REGISTRY.items():
        sig = fn(feats).loc[sl]
        res = B.run(sig, p, r, cost_bps)
        m = B.metrics(res, r, name)
        m["kind"] = kind
        rows.append(m)
        curves[name] = res["equity"]
    for name, fn in S.BENCHMARKS.items():
        res = B.run(fn(feats).loc[sl], p, r, cost_bps)
        m = B.metrics(res, r, name)
        m["kind"] = "benchmark"
        rows.append(m)
        curves[name] = res["equity"]
    # unlevered index buy & hold, for reference
    idx_eq = (1 + p["r_idx"]).cumprod()
    m = B.metrics(pd.DataFrame({"ret": p["r_idx"], "pos": 1.0, "cost": 0.0,
                                "turnover": 0.0}), r, "BH Nasdaq index (1x)")
    m["kind"] = "benchmark"
    rows.append(m)
    curves["BH Nasdaq index (1x)"] = idx_eq

    # The null that isolates SIGNAL from SIZING. Every other reference here runs at
    # a different volatility from the book (BH TQQQ ~69%, index ~23%, book ~16%), so
    # comparing against them alone credits the strategy with a vol reduction that
    # targeting delivers on its own. See benchmarks.py.
    # p/r, not panel/rf_d: run_all slices to [start:end], and a benchmark computed
    # over a different window than the strategies is not a benchmark.
    for _b in BM.rows(p, r, cost_bps=cost_bps):
        rows.append(_b)
    return pd.DataFrame(rows), curves


def fmt(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["total_x"] = d["total_x"].map(lambda v: f"{v:,.6g}")
    for c in ("cagr", "vol", "max_dd", "time_in_mkt", "pct_long", "pct_short",
              "best_yr", "worst_yr", "pos_years", "cost_drag_yr"):
        d[c] = (d[c] * 100).map(lambda v: f"{v:.1f}%")
    for c in ("sharpe", "sortino", "calmar", "turnover_yr", "longest_dd_yrs"):
        d[c] = d[c].map(lambda v: f"{v:.2f}")
    return d


def main():
    panel, rf_d, feats = build_panel()
    cal = panel.attrs["calibration"]
    print(f"\nPanel: {panel.index.min().date()} -> {panel.index.max().date()}  "
          f"({(panel.index.max()-panel.index.min()).days/365.25:.1f} years, {len(panel):,} days)")
    print(f"Real fund prices from {panel.attrs['real_from'].date()}; simulated before.\n")

    cols = ["strategy", "kind", "total_x", "cagr", "vol", "sharpe", "sortino", "max_dd",
            "calmar", "time_in_mkt", "pct_long", "pct_short", "turnover_yr",
            "worst_yr", "best_yr", "pos_years", "longest_dd_yrs"]

    full, curves = run_all(panel, rf_d, feats)
    full = full.sort_values("sharpe", ascending=False)
    print("=" * 150)
    print("FULL SAMPLE  1971-2026 (55.5y)  |  ranked by Sharpe")
    print("=" * 150)
    print(fmt(full)[cols].to_string(index=False))

    windows = {
        "1971-1985 (Composite proxy)": ("1971-01-01", "1985-12-31"),
        "1986-1999 (real NDX, pre-fund)": ("1986-01-01", "1999-12-31"),
        "2000-2009 (dot-com + GFC)": ("2000-01-01", "2009-12-31"),
        "2010-2026 (REAL TQQQ/SQQQ)": ("2010-02-11", None),
    }
    sub = {}
    for label, (a, b) in windows.items():
        t, _ = run_all(panel, rf_d, feats, a, b)
        sub[label] = t.set_index("strategy")
        print("\n" + "=" * 150)
        print(f"WINDOW: {label}")
        print("=" * 150)
        print(fmt(t.sort_values("sharpe", ascending=False))[cols].to_string(index=False))

    full.to_csv(OUT / "results_full_sample.csv", index=False)
    pd.concat({k: v for k, v in sub.items()}).to_csv(OUT / "results_by_window.csv")
    pd.DataFrame(curves).to_csv(OUT / "equity_curves.csv")
    json.dump({"calibration": cal,
               "panel_start": str(panel.index.min().date()),
               "panel_end": str(panel.index.max().date())},
              open(OUT / "meta.json", "w"), indent=2, default=str)
    print(f"\nwrote {OUT}/results_full_sample.csv, results_by_window.csv, equity_curves.csv")
    return panel, rf_d, feats, full, curves


if __name__ == "__main__":
    main()
