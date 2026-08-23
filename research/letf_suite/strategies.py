"""The strategy suite (v2 -- engineered for daily-reset leveraged funds).

Same ten ideas as the naive control in strategies_naive.py, but each one carries
the four structural corrections in helpers.py. Every correction addresses a
failure mode of 3x funds that is known *before* looking at any result:
whipsaw cost, sign-chatter, the negative drift of a short leg against a rising
index, and variance drag.

Signal convention: s in [-1, +1].  s > 0 -> TQQQ at weight |s|
                                   s < 0 -> SQQQ at weight |s|
                                   s = 0 -> cash (T-bill)

Parameters are round, conventional numbers (50/200, 63-day ROC, +/-1 sigma,
35% vol target). run_robustness.py sweeps every one of them.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import helpers as H

VOL_TARGET = 0.35


def _bear(f: pd.DataFrame) -> pd.DataFrame:
    """Confirmations required before any SQQQ (short) exposure is allowed."""
    return pd.DataFrame({"below_ma": f["px"] < f["sma200"], "roc_neg": f["roc63"] < 0})


# ---------------------------------------------------------------- momentum ----

def s01_ma_cross(f: pd.DataFrame, band: float = 0.01) -> pd.Series:
    """Dual MA regime with a 1% deadband and a gated short leg.

    The band means the 50/200 must separate by 1% to flip the book, not merely
    touch -- which is where the naive version bleeds.
    """
    raw = f["sma50"] / f["sma200"] - 1.0
    return H.short_gate(H.deadband(raw, -band, band), _bear(f))


def s02_roc_asym(f: pd.DataFrame, long_thr: float = 0.02, short_thr: float = -0.08) -> pd.Series:
    """Rate-of-change momentum with an asymmetric trigger.

    Going long needs +2%; going short needs -8%. The asymmetry is deliberate:
    the index rises over time, so a short must clear a much higher bar to be
    worth its negative carry.
    """
    return H.short_gate(H.deadband(f["roc63"], short_thr, long_thr), _bear(f))


def s03_vel_accel(f: pd.DataFrame, acc_floor: float = -0.50, hold: int = 5) -> pd.Series:
    """Velocity with acceleration as the veto, plus a 5-day minimum hold.

    Long while the trend is moving up and not collapsing (acceleration above a
    floor). Short only when velocity, acceleration and the 200-day all agree.
    """
    s = pd.Series(0.0, index=f.index)
    s[(f["vel21"] > 0) & (f["acc21"] > acc_floor)] = 1.0
    s[(f["vel21"] < 0) & (f["acc21"] < 0)] = -1.0
    return H.min_hold(H.short_gate(s, _bear(f)), hold)


def s04_roc_ensemble(f: pd.DataFrame, horizons=(21, 63, 126, 252),
                     min_agree: float = 0.5) -> pd.Series:
    """Multi-horizon ROC vote; exposure = agreement, but only past half-majority.

    A 2-2 split is genuine ambiguity and pays cash rather than a coin-flip 3x bet.
    """
    v = pd.concat([np.sign(f[f"roc{n}"]) for n in horizons], axis=1).mean(axis=1)
    s = v.where(v.abs() >= min_agree, 0.0).fillna(0.0)
    return H.short_gate(s, _bear(f))


def s05_trend_accel_guard(f: pd.DataFrame, acc_exit: float = -0.35, hold: int = 5) -> pd.Series:
    """Price vs the 200-day, with acceleration as a circuit breaker.

    Steps aside when acceleration collapses -- the signature of a trend rolling
    over -- instead of waiting for the moving average to catch up.
    """
    above = f["px"] > f["sma200"]
    s = pd.Series(0.0, index=f.index)
    s[above] = 1.0
    s[above & (f["acc21"] < acc_exit)] = 0.0
    s[(~above) & (f["vel21"] < 0) & (f["acc21"] < 0)] = -1.0
    return H.min_hold(H.short_gate(s, _bear(f)), hold)


# ----------------------------------------------------------- mean reversion ----

def s06_mr_zscore(f: pd.DataFrame, entry: float = 1.5, exit_z: float = 0.5,
                  hold: int = 2) -> pd.Series:
    """Symmetric reversion, deliberately left unfiltered as the control.

    Stretched down -> TQQQ; stretched up -> SQQQ; flat inside 0.5 sigma. Kept
    naive on purpose so the suite contains an honest test of whether raw
    mean reversion survives 3x compounding at all.
    """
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
    return H.min_hold(pd.Series(out, index=f.index), hold)


def s07_mr_roc_shock(f: pd.DataFrame, thr: float = 0.04, hold: int = 3) -> pd.Series:
    """Fade a sharp 3-day ROC shock, sized down when volatility is high.

    Dip-buying runs in every regime; rip-fading (the SQQQ side) only below the
    200-day, because fading strength in a bull market is how reversion books die.
    """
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
    s = H.short_gate(pd.Series(out, index=f.index), _bear(f))
    return H.vol_scale(s, f["vol20_letf"], VOL_TARGET)


def s08_mr_in_trend(f: pd.DataFrame, entry: float = 1.0, max_hold: int = 10) -> pd.Series:
    """Reversion that never fights the regime.

    Above the 200-day: buy the dip with TQQQ. Below it: fade the rip with SQQQ.
    Exits on mean-touch or a 10-day time stop, so a losing fade cannot compound
    into a 3x disaster.
    """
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
    return pd.Series(out, index=f.index)


# ------------------------------------------------------------------ hybrid ----

def s09_hybrid(f: pd.DataFrame, base_w: float = 0.7, tilt_w: float = 0.3,
               entry: float = 1.5) -> pd.Series:
    """Trend core at 0.7 with a 0.3 reversion tilt, then vol-scaled.

    The tilt trims into blow-offs and adds into washouts without ever inverting
    the primary trend call.
    """
    core = H.deadband(f["sma50"] / f["sma200"] - 1.0, -0.01, 0.01)
    z = f["z20"]
    tilt = pd.Series(0.0, index=f.index)
    tilt[z < -entry] = 1.0
    tilt[z > entry] = -1.0
    s = H.short_gate((base_w * core + tilt_w * tilt).clip(-1, 1).fillna(0.0), _bear(f))
    return H.vol_scale(s, f["vol20_letf"], VOL_TARGET)


def s10_voltarget_trend(f: pd.DataFrame, target: float = VOL_TARGET) -> pd.Series:
    """Trend direction, exposure sized to a realised-vol target.

    Volatility is the specific thing that destroys a daily-reset 3x fund, so this
    is the only rule in the suite that manages the actual failure mode rather
    than trying to out-predict it.
    """
    direction = H.short_gate(
        H.deadband(f["sma50"] / f["sma200"] - 1.0, -0.01, 0.01), _bear(f))
    direction = direction.where(
        (direction <= 0) | (f["roc63"] > 0), 0.0)      # long needs ROC confirmation
    return H.vol_scale(direction, f["vol20_letf"], target)


# --------------------------------------------------------------- benchmarks ----

def bh_tqqq(f: pd.DataFrame) -> pd.Series:
    return pd.Series(1.0, index=f.index)


def bh_sqqq(f: pd.DataFrame) -> pd.Series:
    return pd.Series(-1.0, index=f.index)


REGISTRY = {
    "S01 MA cross + deadband":     (s01_ma_cross, "momentum"),
    "S02 ROC asymmetric":          (s02_roc_asym, "momentum"),
    "S03 Velocity + acceleration": (s03_vel_accel, "momentum"),
    "S04 Multi-horizon ROC vote":  (s04_roc_ensemble, "momentum"),
    "S05 Trend + accel guard":     (s05_trend_accel_guard, "momentum"),
    "S06 Z-score reversion (raw)": (s06_mr_zscore, "reversion"),
    "S07 ROC(3) shock fade":       (s07_mr_roc_shock, "reversion"),
    "S08 Reversion within trend":  (s08_mr_in_trend, "reversion"),
    "S09 Hybrid trend+reversion":  (s09_hybrid, "hybrid"),
    "S10 Vol-targeted trend":      (s10_voltarget_trend, "hybrid"),
}

BENCHMARKS = {
    "BH TQQQ (buy & hold)": bh_tqqq,
    "BH SQQQ (buy & hold)": bh_sqqq,
}
