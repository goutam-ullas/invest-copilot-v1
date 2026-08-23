# app/engines/verdict_band.py
"""The NEUTRAL band, scaled to the name and the horizon.

WHAT IS WRONG WITH A FIXED BAND
    `analyst_calibration._HOLD_HIT_BAND = 0.05` treats a NEUTRAL as "moves less
    than 5%" for every name at every horizon. Measured on the 1,659-prediction
    scored cohort:

        median |absolute 3m move|   10.6%
        median |excess 3m move|     11.2%
        inside the current +/-5%    24.0%

    So the recorded "NEUTRAL hits 24%" is not a skill reading. It is a band set at
    roughly half the width a coin-flip NEUTRAL would need (+/-10.6%).

    The decisive number is the dispersion ACROSS names. Per-name mean |excess 3m
    move|, 151 names: p10 = 2.4%, p90 = 34.8% -- a **14.4x spread**. A single
    constant cannot fit both ends: +/-5% is generous for a name that typically
    moves 2.4% and near-impossible for one that moves 34.8%.

    That is the real defect. A fixed band makes NEUTRAL **a different claim for
    every name**, so an aggregate hit rate mixes skill with volatility and cannot
    be interpreted as either.

WHAT THIS DOES
    band = k * sigma(name, horizon). The SAME claim for every name, in the name's
    own units, so hit rates become comparable across names and horizons.

READ THIS BEFORE QUOTING ANY BEFORE/AFTER
    Widening a band mechanically raises the NEUTRAL hit rate. That is a
    RE-DEFINITION of the claim, not an improvement in skill, and it must never be
    reported as one. Hit rates computed under different bands are not comparable.
    `describe()` carries the band id for exactly this reason -- a scored row
    without one cannot be compared to anything.
"""
from __future__ import annotations

import math
import os

BAND_ID = "neutral-band:v1"

# k is in units of the name's own horizon sigma. Declared, not tuned:
# under a normal, E|X| = sigma*sqrt(2/pi) = 0.798*sigma, so k = 0.8 puts the band
# at the name's own MEDIAN absolute move -- a NEUTRAL that is right half the time
# by chance. That is the neutral reference point, chosen so the band asserts
# nothing about difficulty; make it smaller to demand a stronger claim.
NEUTRAL_BAND_K = float(os.getenv("NEUTRAL_BAND_K", "0.8"))
# Floor and cap keep a degenerate sigma from producing an absurd band.
_BAND_MIN = float(os.getenv("NEUTRAL_BAND_MIN", "0.02"))
_BAND_MAX = float(os.getenv("NEUTRAL_BAND_MAX", "0.60"))
_TRADING_DAYS = 252.0


def horizon_sigma(daily_vol: float | None, horizon_days: float) -> float | None:
    """Scale a daily return sigma to the horizon by sqrt(t). None in, None out."""
    if daily_vol is None or daily_vol <= 0 or horizon_days <= 0:
        return None
    return float(daily_vol) * math.sqrt(float(horizon_days))


def neutral_band(daily_vol: float | None, horizon_days: float,
                 k: float | None = None) -> float | None:
    """Half-width of the NEUTRAL band for one name at one horizon.

    Returns None when the name's volatility is unknown — a band that cannot be
    computed must be ABSENT, not silently defaulted, or an unknown-vol name is
    scored against a number nobody chose.
    """
    sig = horizon_sigma(daily_vol, horizon_days)
    if sig is None:
        return None
    kk = NEUTRAL_BAND_K if k is None else float(k)
    return max(_BAND_MIN, min(_BAND_MAX, kk * sig))


def is_neutral_hit(move: float, daily_vol: float | None, horizon_days: float,
                   k: float | None = None) -> bool | None:
    """Did a NEUTRAL call hold? None when the band is not computable — an
    unscoreable prediction must not be counted as a miss."""
    b = neutral_band(daily_vol, horizon_days, k)
    if b is None:
        return None
    return abs(float(move)) < b


def describe() -> dict:
    return {
        "band_id": BAND_ID,
        "k_sigma": NEUTRAL_BAND_K,
        "min": _BAND_MIN,
        "max": _BAND_MAX,
        "basis": "k * name daily sigma * sqrt(horizon_days)",
        "comparability_warning": (
            "hit rates computed under different band ids or different k are NOT "
            "comparable; widening a band raises the NEUTRAL hit rate mechanically"),
    }
