"""Risk-adjusted EOD suite: ten strategies whose objective is Sharpe, not total return.

Every strategy is the same two-part object:

    position  =  direction(indicators)  x  risk_sizing(realised vol)

The direction rule is where momentum or mean reversion lives. The sizing layer is what
makes the result risk-adjusted: exposure is inversely proportional to the fund's own
realised volatility, so the book targets a constant risk budget rather than a constant
dollar stake. On a daily-reset 3x product this is not cosmetic -- variance drag scales
with the square of leverage, so cutting size in high-vol regimes raises compounded
return *and* lowers volatility at the same time.

Each strategy exposes a small parameter grid. Nothing here is tuned by hand; walkforward.py
picks each parameter from trailing data only, then trades the next block forward.

Signal convention: s in [-1, +1].  s > 0 -> TQQQ at weight |s|
                                   s < 0 -> SQQQ at weight |s|
                                   s = 0 -> cash (T-bill)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import helpers as H

# Shared grids. `vt` is the annualised volatility target; `sw` scales the short leg
# (1.0 = symmetric, 0.5 = half size, 0.0 = go to cash instead of shorting).
VT = [0.15, 0.20, 0.30]
SW = [0.0, 0.5, 1.0]


def _bear(f: pd.DataFrame) -> pd.DataFrame:
    """Confirmations required before any SQQQ exposure."""
    return pd.DataFrame({"below_ma": f["px"] < f["sma200"], "roc_neg": f["roc63"] < 0})


def _size(direction: pd.Series, f: pd.DataFrame, vt: float, sw: float) -> pd.Series:
    """Apply the short-leg weight, then the volatility target."""
    d = direction.fillna(0.0)
    d = d.where(d >= 0, d * sw)
    return H.vol_scale(d, f["vol20_letf"], vt)


# ----------------------------------------------------------------- momentum ----

def m1_ma_trend(f, vt=0.20, sw=0.5, band=0.01):
    """50/200 moving-average regime with a deadband, risk-sized."""
    raw = f["sma50"] / f["sma200"] - 1.0
    return _size(H.short_gate(H.deadband(raw, -band, band), _bear(f)), f, vt, sw)


def m2_roc(f, vt=0.20, sw=0.5, long_thr=0.02, short_thr=-0.08):
    """63-day rate of change with an asymmetric trigger, risk-sized."""
    d = H.deadband(f["roc63"], short_thr, long_thr)
    return _size(H.short_gate(d, _bear(f)), f, vt, sw)


def m3_vel_accel(f, vt=0.20, sw=0.5, acc_floor=-0.50, hold=5):
    """Velocity sets direction, acceleration vetoes it. Risk-sized."""
    s = pd.Series(0.0, index=f.index)
    s[(f["vel21"] > 0) & (f["acc21"] > acc_floor)] = 1.0
    s[(f["vel21"] < 0) & (f["acc21"] < 0)] = -1.0
    return _size(H.min_hold(H.short_gate(s, _bear(f)), hold), f, vt, sw)


def m4_roc_vote(f, vt=0.20, sw=0.5, min_agree=0.5):
    """ROC over 21/63/126/252 days votes; exposure equals agreement. Risk-sized."""
    v = pd.concat([np.sign(f[f"roc{n}"]) for n in (21, 63, 126, 252)], axis=1).mean(axis=1)
    s = v.where(v.abs() >= min_agree, 0.0).fillna(0.0)
    return _size(H.short_gate(s, _bear(f)), f, vt, sw)


def m5_accel_guard(f, vt=0.20, sw=0.5, acc_exit=-0.35, hold=5):
    """200-day trend with acceleration as a circuit breaker. Risk-sized."""
    above = f["px"] > f["sma200"]
    s = pd.Series(0.0, index=f.index)
    s[above] = 1.0
    s[above & (f["acc21"] < acc_exit)] = 0.0
    s[(~above) & (f["vel21"] < 0) & (f["acc21"] < 0)] = -1.0
    return _size(H.min_hold(H.short_gate(s, _bear(f)), hold), f, vt, sw)


# ------------------------------------------------------------ mean reversion ----

def r6_zscore(f, vt=0.15, sw=0.5, entry=1.5, exit_z=0.5):
    """Symmetric reversion around the 20-day mean, risk-sized."""
    z = f["z20"].to_numpy()
    out, state = np.zeros(len(z)), 0.0
    for i, zi in enumerate(z):
        if np.isnan(zi):
            out[i] = 0.0
            continue
        if state == 0.0:
            state = 1.0 if zi < -entry else (-1.0 if zi > entry else 0.0)
        elif abs(zi) < exit_z:
            state = 0.0
        out[i] = state
    return _size(pd.Series(out, index=f.index), f, vt, sw)


def r7_shock_fade(f, vt=0.15, sw=0.5, thr=0.04, hold=3):
    """Fade a sharp 3-day ROC move for a fixed holding period. Risk-sized."""
    r3 = f["roc3"].to_numpy()
    out = np.zeros(len(r3))
    remaining, side = 0, 0.0
    for i, v in enumerate(r3):
        if remaining > 0:
            out[i] = side
            remaining -= 1
            continue
        if np.isnan(v):
            continue
        if v < -thr:
            side, remaining = 1.0, hold - 1
        elif v > thr:
            side, remaining = -1.0, hold - 1
        else:
            side = 0.0
        out[i] = side
    return _size(H.short_gate(pd.Series(out, index=f.index), _bear(f)), f, vt, sw)


def r8_reversion_in_trend(f, vt=0.20, sw=0.5, entry=1.0, max_hold=10):
    """Buy dips above the 200-day, fade rips below it. Time-stopped, risk-sized."""
    z = f["z20"].to_numpy()
    up = (f["px"] > f["sma200"]).to_numpy()
    ok = f["sma200"].notna().to_numpy() & ~np.isnan(z)
    out = np.zeros(len(z))
    state, age = 0.0, 0
    for i in range(len(z)):
        if not ok[i]:
            state, age = 0.0, 0
            continue
        if state == 0.0:
            if up[i] and z[i] < -entry:
                state, age = 1.0, 0
            elif (not up[i]) and z[i] > entry:
                state, age = -1.0, 0
        else:
            age += 1
            hit = (state > 0 and (z[i] > 0 or not up[i])) or (state < 0 and (z[i] < 0 or up[i]))
            if hit or age >= max_hold:
                state, age = 0.0, 0
        out[i] = state
    return _size(pd.Series(out, index=f.index), f, vt, sw)


# -------------------------------------------------------------------- hybrid ----

def h9_trend_reversion(f, vt=0.20, sw=0.5, base_w=0.7, entry=1.5):
    """Trend core with a reversion tilt layered on, risk-sized."""
    core = H.deadband(f["sma50"] / f["sma200"] - 1.0, -0.01, 0.01)
    z = f["z20"]
    tilt = pd.Series(0.0, index=f.index)
    tilt[z < -entry] = 1.0
    tilt[z > entry] = -1.0
    s = (base_w * core + (1 - base_w) * tilt).clip(-1, 1).fillna(0.0)
    return _size(H.short_gate(s, _bear(f)), f, vt, sw)


def h10_sleeve_ensemble(f, vt=0.20, sw=0.5, mom_w=0.5):
    """Two sleeves -- momentum and mean reversion -- averaged, then risk-sized.

    Diversification across rules is the cheapest Sharpe available: the sleeves
    disagree often, so averaging them cuts variance faster than it cuts return.
    """
    mom = pd.concat([m1_ma_trend(f, 1e9, 1.0), m2_roc(f, 1e9, 1.0), m3_vel_accel(f, 1e9, 1.0),
                     m4_roc_vote(f, 1e9, 1.0), m5_accel_guard(f, 1e9, 1.0)], axis=1).mean(axis=1)
    rev = pd.concat([r6_zscore(f, 1e9, 1.0), r7_shock_fade(f, 1e9, 1.0),
                     r8_reversion_in_trend(f, 1e9, 1.0)], axis=1).mean(axis=1)
    s = (mom_w * mom + (1 - mom_w) * rev).clip(-1, 1).fillna(0.0)
    return _size(s, f, vt, sw)


# `vt=1e9` above makes vol_scale a no-op cap, so sleeves combine raw direction and the
# volatility target is applied once, to the blend -- not compounded per member.

REGISTRY = {
    "M1 MA trend":              (m1_ma_trend, "momentum", {"vt": VT, "sw": SW, "band": [0.005, 0.01, 0.02]}),
    "M2 ROC momentum":          (m2_roc, "momentum", {"vt": VT, "sw": SW, "long_thr": [0.0, 0.02, 0.05]}),
    "M3 Velocity+acceleration": (m3_vel_accel, "momentum", {"vt": VT, "sw": SW, "acc_floor": [-1.0, -0.5, 0.0]}),
    "M4 Multi-horizon ROC":     (m4_roc_vote, "momentum", {"vt": VT, "sw": SW, "min_agree": [0.25, 0.5, 0.75]}),
    "M5 Trend + accel guard":   (m5_accel_guard, "momentum", {"vt": VT, "sw": SW, "acc_exit": [-0.6, -0.35, -0.15]}),
    "R6 Z-score reversion":     (r6_zscore, "reversion", {"vt": VT, "sw": SW, "entry": [1.0, 1.5, 2.0]}),
    "R7 ROC(3) shock fade":     (r7_shock_fade, "reversion", {"vt": VT, "sw": SW, "thr": [0.02, 0.04, 0.06]}),
    "R8 Reversion in trend":    (r8_reversion_in_trend, "reversion", {"vt": VT, "sw": SW, "entry": [0.5, 1.0, 1.5]}),
    "H9 Trend + reversion":     (h9_trend_reversion, "hybrid", {"vt": VT, "sw": SW, "base_w": [0.5, 0.7, 0.9]}),
    "H10 Sleeve ensemble":      (h10_sleeve_ensemble, "hybrid", {"vt": VT, "sw": SW, "mom_w": [0.3, 0.5, 0.7]}),
}
