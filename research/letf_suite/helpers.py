"""Signal-shaping primitives that every leveraged-ETF rule needs.

These are not curve-fitting knobs -- each one targets a known, ex-ante failure
mode of daily-reset leveraged funds:

  deadband      whipsaw. A 3x fund pays 3x the cost of every false flip.
  min_hold      chatter. Raw sign() rules oscillate around the zero line.
  short_gate    asymmetry. The index drifts UP, so a -3x position carries a
                structurally negative expected return and must clear a higher bar.
  vol_scale     variance drag. Leveraged compounding loses ~ (L^2-L)/2 * sigma^2
                per year; capping realised vol is the only direct control.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def deadband(raw: pd.Series, lo: float, hi: float) -> pd.Series:
    """Latch a +1/-1 state, flipping only outside [lo, hi]. Holds inside the band."""
    v = raw.to_numpy(dtype=float)
    out = np.zeros(len(v))
    state = 0.0
    for i, x in enumerate(v):
        if not np.isnan(x):
            if x > hi:
                state = 1.0
            elif x < lo:
                state = -1.0
        out[i] = state
    return pd.Series(out, index=raw.index)


def min_hold(sig: pd.Series, days: int) -> pd.Series:
    """Freeze the position for `days` bars after any change."""
    v = sig.fillna(0.0).to_numpy(dtype=float)
    out = np.zeros(len(v))
    cur, lock = 0.0, 0
    for i, x in enumerate(v):
        if lock > 0:
            out[i] = cur
            lock -= 1
            continue
        if x != cur:
            cur, lock = x, days - 1
        out[i] = cur
    return pd.Series(out, index=sig.index)


def short_gate(sig: pd.Series, conditions: pd.DataFrame) -> pd.Series:
    """Allow the short (SQQQ) leg only where every confirming condition holds."""
    ok = conditions.all(axis=1).reindex(sig.index).fillna(False)
    return sig.where((sig >= 0) | ok, 0.0)


def vol_scale(sig: pd.Series, letf_vol: pd.Series, target: float = 0.35,
              cap: float = 1.0, band: float = 0.10) -> pd.Series:
    """Scale exposure to a realised-vol target, with a rebalance band to cut turnover.

    `band` suppresses re-sizing until the target weight has moved more than 10%
    in absolute terms, which turns a daily drift into a few trades a month.
    """
    scale = (target / letf_vol).clip(upper=cap)
    want = (sig * scale).fillna(0.0)
    w = want.to_numpy(dtype=float)
    out = np.zeros(len(w))
    cur = 0.0
    for i, x in enumerate(w):
        if np.sign(x) != np.sign(cur) or abs(x - cur) > band:
            cur = x
        out[i] = cur
    return pd.Series(out, index=sig.index)
