"""Build a continuous 55-year TQQQ / SQQQ series.

Real fund prices are used wherever they exist (2010-02-11 onward). Before that the
series is *simulated* from the underlying index using the standard daily-reset
leveraged-ETF mechanics:

    r_letf = L * r_index - (L - 1) * rf_daily - expense_daily

where L = +3 (TQQQ) / -3 (SQQQ). For L = -3 the financing term is a credit
(short proceeds earn the rebate), which is what -(L-1) = +4 encodes.

The simulation is validated against the real funds over the 2010-2026 overlap and
the residual drag is re-estimated empirically so the pre-2010 leg carries the
*measured* frictions rather than prospectus assumptions.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import data as D

TQQQ_FEE = 0.0084   # prospectus net expense ratio
SQQQ_FEE = 0.0095
TRADING_DAYS = 252


def underlying(splice: bool = True) -> pd.Series:
    """Nasdaq-100 index, extended back to 1971 with the Nasdaq Composite.

    The Composite leg (1971-02-05 .. 1985-12-31) is chained onto the NDX level so
    the series is continuous; it is a lower-fidelity proxy (broader, less
    concentrated) and every report flags the pre-1986 window separately.
    """
    d = D.load_all()
    ndx, comp = d["ndx"], d["comp"]
    if not splice:
        return ndx.rename("underlying")
    join = ndx.index.min()
    pre = comp[comp.index < join]
    if len(pre) == 0:
        return ndx.rename("underlying")
    scale = ndx.iloc[0] / comp.loc[comp.index[comp.index <= join].max()]
    return pd.concat([pre * scale, ndx]).sort_index().rename("underlying")


def rf_daily(index: pd.DatetimeIndex) -> pd.Series:
    """3M T-bill as a daily decimal rate, forward-filled onto the trading calendar."""
    t = D.fred_series("DTB3") / 100.0
    return t.reindex(index.union(t.index)).ffill().reindex(index).fillna(0.0) / TRADING_DAYS


def simulate(index_ret: pd.Series, leverage: float, fee: float,
             extra_drag_annual: float = 0.0) -> pd.Series:
    rf = rf_daily(index_ret.index)
    financing = (leverage - 1.0) * rf
    return leverage * index_ret - financing - (fee + extra_drag_annual) / TRADING_DAYS


def calibrate(real: pd.Series, index_ret: pd.Series, leverage: float, fee: float) -> dict:
    """Measure how well the mechanics reproduce the real fund over the overlap."""
    sim = simulate(index_ret, leverage, fee)
    df = pd.concat([real.rename("real"), sim.rename("sim")], axis=1).dropna()
    resid = df["real"] - df["sim"]
    beta = np.polyfit(index_ret.reindex(df.index), df["real"], 1)[0]
    return {
        "n": len(df),
        "realized_beta": float(beta),
        "corr": float(df["real"].corr(df["sim"])),
        "resid_drag_annual": float(resid.mean() * TRADING_DAYS),
        "tracking_err_annual": float(resid.std() * np.sqrt(TRADING_DAYS)),
    }


def build(verbose: bool = True) -> pd.DataFrame:
    """Return a daily frame: underlying level/return + TQQQ/SQQQ returns, 1971->today."""
    d = D.load_all()
    idx = underlying()
    idx_ret = idx.pct_change().dropna()

    real_t = d["tqqq"]["close"].pct_change().dropna()
    real_s = d["sqqq"]["close"].pct_change().dropna()

    cal_t = calibrate(real_t, idx_ret, 3.0, TQQQ_FEE)
    cal_s = calibrate(real_s, idx_ret, -3.0, SQQQ_FEE)
    if verbose:
        print("Simulation vs. real fund, 2010-2026 overlap")
        for nm, c in (("TQQQ", cal_t), ("SQQQ", cal_s)):
            print(f"  {nm}: n={c['n']} realized_beta={c['realized_beta']:+.3f} "
                  f"corr={c['corr']:.4f} residual_drag={c['resid_drag_annual']*100:+.2f}%/yr "
                  f"tracking_err={c['tracking_err_annual']*100:.2f}%/yr")

    # Push the measured residual drag back into the pre-2010 leg.
    sim_t = simulate(idx_ret, 3.0, TQQQ_FEE, -cal_t["resid_drag_annual"])
    sim_s = simulate(idx_ret, -3.0, SQQQ_FEE, -cal_s["resid_drag_annual"])

    cut = real_t.index.min()
    tqqq = pd.concat([sim_t[sim_t.index < cut], real_t]).sort_index()
    sqqq = pd.concat([sim_s[sim_s.index < cut], real_s]).sort_index()

    out = pd.DataFrame({
        "px": idx.reindex(idx_ret.index),
        "r_idx": idx_ret,
        "r_tqqq": tqqq.reindex(idx_ret.index),
        "r_sqqq": sqqq.reindex(idx_ret.index),
    }).dropna()
    out.attrs["calibration"] = {"TQQQ": cal_t, "SQQQ": cal_s}
    out.attrs["real_from"] = cut
    return out


if __name__ == "__main__":
    df = build()
    print(f"\npanel n={len(df)}  {df.index.min().date()} -> {df.index.max().date()}")
    for nm, col in (("index", "r_idx"), ("TQQQ", "r_tqqq"), ("SQQQ", "r_sqqq")):
        cum = (1 + df[col]).cumprod()
        yrs = (df.index.max() - df.index.min()).days / 365.25
        print(f"  {nm:6s} buy&hold: total x{cum.iloc[-1]:,.6g}  "
              f"CAGR {(cum.iloc[-1]**(1/yrs)-1)*100:+.2f}%  "
              f"maxDD {((cum/cum.cummax())-1).min()*100:.2f}%")
