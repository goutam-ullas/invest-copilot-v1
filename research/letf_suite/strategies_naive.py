"""NAIVE control suite (v1): the textbook forms, with no LETF-specific engineering.

Signal convention: s in [-1, +1].  s > 0 -> hold TQQQ at weight |s|.
                                    s < 0 -> hold SQQQ at weight |s|.
                                    s = 0 -> cash (T-bill).

Parameters are the textbook defaults (50/200, 20-day z, 1.5 sigma, 63-day ROC),
deliberately NOT tuned on this sample. run.py sweeps them afterwards to show how
much the results depend on the exact numbers.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import indicators as I


# ---------------------------------------------------------------- momentum ----

def s01_ma_cross(f: pd.DataFrame, fast: int = 50, slow: int = 200) -> pd.Series:
    """Dual moving-average regime. Always invested, long or short. The classic."""
    return np.sign(f[f"sma{fast}"] - f[f"sma{slow}"]).fillna(0.0)


def s02_roc_sign(f: pd.DataFrame, n: int = 63) -> pd.Series:
    """Pure rate-of-change momentum: sign of the 3-month return."""
    return np.sign(f[f"roc{n}"]).fillna(0.0)


def s03_vel_accel(f: pd.DataFrame, vel_thr: float = 0.0, acc_thr: float = 0.0) -> pd.Series:
    """Velocity AND acceleration must agree. Trend is moving *and* still building.

    Disagreement (rising but decelerating) goes to cash rather than betting either
    way -- that is the whole point of the second derivative.
    """
    v, a = f["vel21"], f["acc21"]
    s = pd.Series(0.0, index=f.index)
    s[(v > vel_thr) & (a > acc_thr)] = 1.0
    s[(v < -vel_thr) & (a < -acc_thr)] = -1.0
    return s.fillna(0.0)


def s04_roc_ensemble(f: pd.DataFrame, horizons=(21, 63, 126, 252)) -> pd.Series:
    """Multi-horizon ROC vote. Exposure scales with how many horizons agree."""
    votes = [np.sign(f[f"roc{n}"]) for n in horizons]
    return pd.concat(votes, axis=1).mean(axis=1).fillna(0.0)


def s05_trend_accel_guard(f: pd.DataFrame, acc_exit: float = -0.35) -> pd.Series:
    """Price-vs-SMA200 trend, with acceleration as a circuit breaker.

    Long above the 200-day, but step aside when acceleration collapses -- the
    signature of a trend rolling over. Short only when price is below the 200-day
    AND velocity confirms.
    """
    above = f["px"] > f["sma200"]
    s = pd.Series(0.0, index=f.index)
    s[above] = 1.0
    s[above & (f["acc21"] < acc_exit)] = 0.0
    s[(~above) & (f["vel21"] < 0)] = -1.0
    return s.fillna(0.0)


# ----------------------------------------------------------- mean reversion ----

def s06_mr_zscore(f: pd.DataFrame, entry: float = 1.5, exit_z: float = 0.5) -> pd.Series:
    """Symmetric reversion with a hysteresis band: enter at +/-1.5 sigma, exit at 0.5.

    Stretched down -> long TQQQ. Stretched up -> long SQQQ (i.e. short the index).
    """
    z = f["z20"].to_numpy()
    out = np.zeros(len(z))
    state = 0.0
    for i, zi in enumerate(z):
        if np.isnan(zi):
            out[i] = 0.0
            continue
        if state == 0.0:
            if zi < -entry:
                state = 1.0
            elif zi > entry:
                state = -1.0
        elif abs(zi) < exit_z:
            state = 0.0
        out[i] = state
    return pd.Series(out, index=f.index)


def s07_mr_roc_shock(f: pd.DataFrame, thr: float = 0.04, hold: int = 3) -> pd.Series:
    """Short-horizon ROC shock fade: a sharp 3-day move reverts. Fixed holding period."""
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
    return pd.Series(out, index=f.index)


def s08_mr_in_trend(f: pd.DataFrame, entry: float = 1.0, exit_z: float = 0.0) -> pd.Series:
    """Reversion, but only *with* the primary trend.

    Above the 200-day: buy dips with TQQQ. Below it: sell rips with SQQQ.
    Never fights the regime -- the fix for naive reversion's fatal flaw of
    catching every falling knife in a bear market.
    """
    z = f["z20"].to_numpy()
    up = (f["px"] > f["sma200"]).to_numpy()
    ok = f["sma200"].notna().to_numpy()
    out = np.zeros(len(z))
    state = 0.0
    for i in range(len(z)):
        if np.isnan(z[i]) or not ok[i]:
            out[i] = 0.0
            state = 0.0
            continue
        if state == 0.0:
            if up[i] and z[i] < -entry:
                state = 1.0
            elif (not up[i]) and z[i] > entry:
                state = -1.0
        else:
            if state > 0 and (z[i] > exit_z or not up[i]):
                state = 0.0
            elif state < 0 and (z[i] < -exit_z or up[i]):
                state = 0.0
        out[i] = state
    return pd.Series(out, index=f.index)


# ------------------------------------------------------------------ hybrid ----

def s09_hybrid_trend_reversion(f: pd.DataFrame, base_w: float = 0.7,
                               tilt_w: float = 0.3, entry: float = 1.5) -> pd.Series:
    """Momentum core sized at 0.7, with a reversion tilt of 0.3 layered on top.

    The tilt fades stretch *against* the core, so the book de-risks into blow-off
    moves and adds into washouts without ever inverting the primary trend call.
    """
    core = np.sign(f["sma50"] - f["sma200"]).fillna(0.0)
    z = f["z20"]
    tilt = pd.Series(0.0, index=f.index)
    tilt[z < -entry] = 1.0
    tilt[z > entry] = -1.0
    return (base_w * core + tilt_w * tilt).clip(-1, 1).fillna(0.0)


def s10_voltarget_trend(f: pd.DataFrame, target_vol: float = 0.35,
                        max_w: float = 1.0) -> pd.Series:
    """Trend direction, but exposure inversely scaled to realised volatility.

    Direction: 200-day trend confirmed by 63-day ROC. Size: target_vol / realised
    vol of the fund itself. Volatility is what kills a daily-reset 3x product, so
    this is the one strategy that manages the actual failure mode.
    """
    direction = pd.Series(0.0, index=f.index)
    up = (f["px"] > f["sma200"]) & (f["roc63"] > 0)
    dn = (f["px"] < f["sma200"]) & (f["roc63"] < 0)
    direction[up] = 1.0
    direction[dn] = -1.0
    scale = (target_vol / f["vol20_letf"]).clip(upper=max_w)
    return (direction * scale).fillna(0.0)


# --------------------------------------------------------------- benchmarks ----

def bh_tqqq(f: pd.DataFrame) -> pd.Series:
    return pd.Series(1.0, index=f.index)


def bh_sqqq(f: pd.DataFrame) -> pd.Series:
    return pd.Series(-1.0, index=f.index)


REGISTRY = {
    "S01 MA cross 50/200":        (s01_ma_cross,  "momentum"),
    "S02 ROC(63) sign":           (s02_roc_sign,  "momentum"),
    "S03 Velocity+Acceleration":  (s03_vel_accel, "momentum"),
    "S04 Multi-horizon ROC vote": (s04_roc_ensemble, "momentum"),
    "S05 Trend + accel guard":    (s05_trend_accel_guard, "momentum"),
    "S06 Z-score reversion":      (s06_mr_zscore, "reversion"),
    "S07 ROC(3) shock fade":      (s07_mr_roc_shock, "reversion"),
    "S08 Reversion within trend": (s08_mr_in_trend, "reversion"),
    "S09 Hybrid trend+reversion": (s09_hybrid_trend_reversion, "hybrid"),
    "S10 Vol-targeted trend":     (s10_voltarget_trend, "hybrid"),
}

BENCHMARKS = {
    "BH TQQQ (buy & hold)": bh_tqqq,
    "BH SQQQ (buy & hold)": bh_sqqq,
}
