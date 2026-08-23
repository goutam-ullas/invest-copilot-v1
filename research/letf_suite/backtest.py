"""Backtest engine.

Execution convention (no lookahead): a signal formed from data through the close
of day t-1 is executed at that close, and earns day t's return. Cash not deployed
earns the 3-month T-bill. Turnover is charged one-way; flipping TQQQ -> SQQQ is
2.0 units of turnover and pays the cost twice, as it should.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252
COST_BPS = 5.0  # one-way, in basis points of traded notional


def run(signal: pd.Series, panel: pd.DataFrame, rf_d: pd.Series,
        cost_bps: float = COST_BPS) -> pd.DataFrame:
    sig = signal.reindex(panel.index).fillna(0.0).clip(-1, 1)
    pos = sig.shift(1).fillna(0.0)

    r_inst = np.where(pos > 0, panel["r_tqqq"], np.where(pos < 0, panel["r_sqqq"], 0.0))
    gross = np.abs(pos) * r_inst + (1.0 - np.abs(pos)) * rf_d.reindex(panel.index).fillna(0.0)
    turnover = pos.diff().abs().fillna(np.abs(pos.iloc[0]) if len(pos) else 0.0)
    cost = turnover * (cost_bps / 10_000.0)
    net = gross - cost

    return pd.DataFrame({
        "pos": pos,
        "gross": gross,
        "cost": cost,
        "ret": net,
        "equity": (1.0 + net).cumprod(),
        "turnover": turnover,
    }, index=panel.index)


def metrics(res: pd.DataFrame, rf_d: pd.Series, label: str = "") -> dict:
    r = res["ret"].dropna()
    if len(r) < 2:
        return {"strategy": label}
    eq = (1.0 + r).cumprod()
    yrs = (r.index[-1] - r.index[0]).days / 365.25
    total = float(eq.iloc[-1])
    cagr = total ** (1.0 / yrs) - 1.0 if total > 0 else -1.0
    vol = float(r.std() * np.sqrt(TRADING_DAYS))
    excess = r - rf_d.reindex(r.index).fillna(0.0)
    sharpe = float(excess.mean() / r.std() * np.sqrt(TRADING_DAYS)) if r.std() > 0 else 0.0
    downside = r[r < 0].std()
    sortino = float(excess.mean() / downside * np.sqrt(TRADING_DAYS)) if downside and downside > 0 else np.nan
    dd = eq / eq.cummax() - 1.0
    maxdd = float(dd.min())
    ann = (1.0 + r).groupby(r.index.year).prod() - 1.0
    return {
        "strategy": label,
        "years": round(yrs, 1),
        "total_x": total,
        "cagr": cagr,
        "vol": vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_dd": maxdd,
        "calmar": float(cagr / abs(maxdd)) if maxdd < 0 else np.nan,
        "time_in_mkt": float((res["pos"].abs() > 0).mean()),
        "pct_long": float((res["pos"] > 0).mean()),
        "pct_short": float((res["pos"] < 0).mean()),
        "turnover_yr": float(res["turnover"].sum() / yrs),
        "cost_drag_yr": float(res["cost"].sum() / yrs),
        "best_yr": float(ann.max()),
        "worst_yr": float(ann.min()),
        "pos_years": float((ann > 0).mean()),
        "longest_dd_yrs": _longest_dd(dd) / TRADING_DAYS,
    }


def _longest_dd(dd: pd.Series) -> int:
    longest = cur = 0
    for v in dd.values:
        cur = 0 if v >= -1e-12 else cur + 1
        longest = max(longest, cur)
    return longest
