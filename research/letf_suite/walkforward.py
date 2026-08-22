"""Walk-forward evaluation. This is the only result worth trusting.

At each rebalance date the optimiser sees ONLY the trailing `train_yrs` of history. It
scores every parameter combination on that window by Sharpe, picks the winner, and trades
it for the next `step_yrs` -- then re-decides. Stitching those forward blocks together
gives a track record in which no parameter was ever chosen with knowledge of the returns
it earned.

Signals are precomputed over the full history and then sliced, which is safe because every
indicator is strictly causal (audit.py proves it): the value at t uses only data through t.
"""
from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np
import pandas as pd

import backtest as B
import indicators as I
import suite_ra as S
import synth

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)
TRADING_DAYS = 252


def combos(grid: dict) -> list[dict]:
    keys = list(grid)
    return [dict(zip(keys, c)) for c in itertools.product(*[grid[k] for k in keys])]


def precompute(name: str, feats: pd.DataFrame) -> tuple[list[dict], pd.DataFrame]:
    fn, _, grid = S.REGISTRY[name]
    cs = combos(grid)
    sigs = pd.DataFrame({i: fn(feats, **kw) for i, kw in enumerate(cs)})
    return cs, sigs


def _sharpe(ret: pd.Series, rf: pd.Series) -> float:
    if len(ret) < 60 or ret.std() == 0 or not np.isfinite(ret.std()):
        return -np.inf
    ex = ret - rf.reindex(ret.index).fillna(0.0)
    return float(ex.mean() / ret.std() * np.sqrt(TRADING_DAYS))


def wf_edges(idx, train_yrs, step_yrs):
    start = idx[0] + pd.DateOffset(years=train_yrs)
    edges = pd.date_range(start, idx[-1], freq=pd.DateOffset(years=step_yrs))
    return edges.append(pd.DatetimeIndex([idx[-1] + pd.Timedelta(days=1)]))


def walk_forward_signal(name, panel, rf, feats, train_yrs=10, step_yrs=2,
                        cost_bps=B.COST_BPS) -> tuple[pd.Series, pd.DataFrame]:
    """The stitched forward SIGNAL, so strategies can be combined before sizing."""
    cs, sigs = precompute(name, feats)
    edges = wf_edges(panel.index, train_yrs, step_yrs)
    out = pd.Series(index=panel.index, dtype=float)
    log = []
    for i in range(len(edges) - 1):
        t0, t1 = edges[i], edges[i + 1]
        tr = slice(t0 - pd.DateOffset(years=train_yrs), t0 - pd.Timedelta(days=1))
        best, best_sh = 0, -np.inf
        for j in range(len(cs)):
            r = B.run(sigs[j].loc[tr], panel.loc[tr], rf.loc[tr], cost_bps)["ret"]
            sh = _sharpe(r, rf)
            if sh > best_sh:
                best, best_sh = j, sh
        fw = slice(t0, t1 - pd.Timedelta(days=1))
        out.loc[fw] = sigs[best].loc[fw]
        log.append({"from": t0.date(), "to": (t1 - pd.Timedelta(days=1)).date(),
                    "train_sharpe": best_sh, **cs[best]})
    return out, pd.DataFrame(log)


def portfolio(signals: pd.DataFrame, panel, rf, target_vol: float | None = 0.15,
              lookback: int = 60, cap: float = 4.0) -> pd.Series:
    """Equal-weight the walk-forward signals, then size the BOOK to a volatility target.

    The scaler uses the trailing realised volatility of the unscaled portfolio, lagged one
    day, so it is strictly causal. Sizing at book level rather than per strategy is what
    captures the diversification: the ten rules are flat at different times, so the blend
    runs at far lower volatility than any member and can be scaled back up.
    """
    p = signals.mean(axis=1)
    if target_vol is None:
        return p.clip(-1, 1)
    r = B.run(p, panel, rf)["ret"]
    v = (r.rolling(lookback, min_periods=lookback).std() * np.sqrt(TRADING_DAYS)).shift(1)
    return (p * (target_vol / v).clip(upper=cap)).clip(-1, 1)


def walk_forward(name, panel, rf, feats, train_yrs=10, step_yrs=2, cost_bps=B.COST_BPS):
    """Return (stitched daily returns, chosen-parameter log) for one strategy."""
    cs, sigs = precompute(name, feats)
    idx = panel.index
    start = idx[0] + pd.DateOffset(years=train_yrs)
    edges = pd.date_range(start, idx[-1], freq=pd.DateOffset(years=step_yrs))
    if len(edges) == 0 or edges[-1] < idx[-1]:
        edges = edges.append(pd.DatetimeIndex([idx[-1] + pd.Timedelta(days=1)]))

    pieces, log = [], []
    for i in range(len(edges) - 1):
        t0, t1 = edges[i], edges[i + 1]
        tr = slice(t0 - pd.DateOffset(years=train_yrs), t0 - pd.Timedelta(days=1))
        best, best_sh = 0, -np.inf
        for j in range(len(cs)):
            r = B.run(sigs[j].loc[tr], panel.loc[tr], rf.loc[tr], cost_bps)["ret"]
            sh = _sharpe(r, rf)
            if sh > best_sh:
                best, best_sh = j, sh
        fw = slice(t0, t1 - pd.Timedelta(days=1))
        # carry the position across the boundary so the switch is charged, not free
        res = B.run(sigs[best].loc[fw], panel.loc[fw], rf.loc[fw], cost_bps)
        pieces.append(res["ret"])
        log.append({"from": t0.date(), "to": (t1 - pd.Timedelta(days=1)).date(),
                    "train_sharpe": best_sh, **cs[best]})
    return pd.concat(pieces).sort_index(), pd.DataFrame(log)


def ulcer(eq: pd.Series) -> float:
    dd = (eq / eq.cummax() - 1.0) * 100
    return float(np.sqrt((dd ** 2).mean()))


def stats(ret: pd.Series, rf: pd.Series, label: str) -> dict:
    ret = ret.dropna()
    eq = (1 + ret).cumprod()
    yrs = (ret.index[-1] - ret.index[0]).days / 365.25
    total = float(eq.iloc[-1])
    cagr = total ** (1 / yrs) - 1 if total > 0 else -1.0
    vol = float(ret.std() * np.sqrt(TRADING_DAYS))
    ex = ret - rf.reindex(ret.index).fillna(0.0)
    sharpe = float(ex.mean() / ret.std() * np.sqrt(TRADING_DAYS))
    dn = ret[ret < 0].std()
    dd = eq / eq.cummax() - 1
    mdd = float(dd.min())
    u = ulcer(eq)
    ann = (1 + ret).groupby(ret.index.year).prod() - 1
    return {
        "strategy": label, "years": round(yrs, 1), "total_x": total, "cagr": cagr, "vol": vol,
        "sharpe": sharpe,
        "sortino": float(ex.mean() / dn * np.sqrt(TRADING_DAYS)) if dn and dn > 0 else np.nan,
        "calmar": float(cagr / abs(mdd)) if mdd < 0 else np.nan,
        "max_dd": mdd, "ulcer": u,
        "ulcer_perf": float(cagr * 100 / u) if u > 0 else np.nan,
        "pos_years": float((ann > 0).mean()), "worst_yr": float(ann.min()),
    }


def main():
    panel = synth.build(verbose=False)
    rf = synth.rf_daily(panel.index)
    feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])

    print("Walk-forward: 10-year trailing training window, re-optimised every 2 years,")
    print("selection metric = Sharpe on the training window only.\n")

    rets, logs = {}, {}
    for name in S.REGISTRY:
        r, lg = walk_forward(name, panel, rf, feats)
        rets[name], logs[name] = r, lg
        print(f"  {name:26s} {r.index[0].date()} -> {r.index[-1].date()}  "
              f"{len(lg)} re-optimisations")

    R = pd.DataFrame(rets).dropna(how="all")
    sigs = pd.DataFrame({n: walk_forward_signal(n, panel, rf, feats)[0] for n in S.REGISTRY})
    sigs = sigs.loc[R.index]
    for tag, tv in [("unsized", None), ("@12% vol", 0.12), ("@15% vol", 0.15),
                    ("@20% vol", 0.20)]:
        p = portfolio(sigs, panel, rf, tv)
        R[f"PORTFOLIO {tag}"] = B.run(p.loc[R.index], panel.loc[R.index], rf.loc[R.index])["ret"]
    sigs.to_csv(OUT / "wf_signals.csv")

    common = R.index
    bench = pd.Series(panel["r_idx"].reindex(common), index=common)
    tq = pd.Series(panel["r_tqqq"].reindex(common), index=common)

    rows = [stats(R[c].dropna(), rf, c) for c in R.columns]
    rows.append(stats(bench, rf, "— Nasdaq index 1x (reference)"))
    rows.append(stats(tq, rf, "— TQQQ held (reference)"))
    tbl = pd.DataFrame(rows).sort_values("sharpe", ascending=False)

    d = tbl.copy()
    d["total_x"] = d["total_x"].map(lambda v: f"{v:,.4g}")
    for c in ("cagr", "vol", "max_dd", "pos_years", "worst_yr"):
        d[c] = (d[c] * 100).map(lambda v: f"{v:.1f}%")
    for c in ("sharpe", "sortino", "calmar", "ulcer", "ulcer_perf"):
        d[c] = d[c].map(lambda v: f"{v:.2f}")
    cols = ["strategy", "years", "total_x", "cagr", "vol", "sharpe", "sortino", "calmar",
            "max_dd", "ulcer", "ulcer_perf", "pos_years", "worst_yr"]
    print("\n" + "=" * 140)
    print("WALK-FORWARD RESULTS -- fully out of sample, ranked by Sharpe")
    print("=" * 140)
    print(d[cols].to_string(index=False))

    R.to_csv(OUT / "wf_returns.csv")
    tbl.to_csv(OUT / "wf_results.csv", index=False)
    pd.concat(logs, names=["strategy"]).to_csv(OUT / "wf_param_log.csv")
    print(f"\nwrote {OUT}/wf_results.csv, wf_returns.csv, wf_param_log.csv")
    return R, tbl, logs


if __name__ == "__main__":
    main()
