"""Walk-forward backtest — pure scoring primitives (NO DB, fully deterministic).

These are the measurement primitives that let the Expectations Engine's quantile
forecasts be scored out-of-sample against the realized outcome — replacing
eyeballed hit-rate/coverage on a handful of anchors with proper proper-scoring-
rule metrics (CRPS, pinball/quantile loss, interval score) plus directional and
bias diagnostics.

Everything here is a pure function of its arguments: no DB, no clock, no globals.
All functions are None-safe on missing inputs (return None rather than raise) so
a single degenerate record never poisons a batch.

Vocabulary
----------
A forecast is a set of quantile points `quantiles = {p10:.., p25:.., p50:.., p75:..,
p90:..}` where the key `pNN` maps to cumulative probability NN/100. Not all keys
need be present — the engine's PIT harness currently emits {p10,p50,p90}. Every
primitive works with whatever subset is available (>= 2 distinct points for the
distributional scores).

`realized` is the single realized value (a price level, when scored in price
space). `spot` is the anchor-date price used to convert a median level into an
implied return for directional / bias diagnostics.
"""
from __future__ import annotations

import math
from typing import Callable

# Trading days per calendar year — used to scale a trailing DAILY vol to the
# forecast horizon under the sqrt-of-time random-walk convention.
_TRADING_DAYS_PER_YEAR = 252.0

# z-score for the 10th/90th percentile of a standard normal (Φ⁻¹(0.90)).
_Z_P90 = 1.2815515594463684

# Map a quantile KEY to its cumulative probability. Extend here if the engine
# ever emits finer quantiles (e.g. p05/p95).
_PROB_BY_KEY: dict[str, float] = {
    "p05": 0.05,
    "p10": 0.10,
    "p25": 0.25,
    "p50": 0.50,
    "p75": 0.75,
    "p90": 0.90,
    "p95": 0.95,
}


def _clean_points(quantiles: dict | None) -> list[tuple[float, float]]:
    """Return a sorted-by-probability list of (prob, value) pairs from a quantile
    dict, dropping any missing/non-numeric entries. Deterministic ordering."""
    if not quantiles or not isinstance(quantiles, dict):
        return []
    pts: list[tuple[float, float]] = []
    for key, prob in _PROB_BY_KEY.items():
        v = quantiles.get(key)
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv != fv:  # NaN
            continue
        pts.append((prob, fv))
    pts.sort(key=lambda t: t[0])
    return pts


def _distinct_values(pts: list[tuple[float, float]]) -> list[float]:
    return sorted({v for _p, v in pts})


def piecewise_cdf(quantiles: dict | None) -> Callable[[float], float] | None:
    """Build a monotone piecewise-linear CDF F(x) from the available quantile
    points (keys p10/p25/p50/p75/p90 -> cumulative probs .10/.25/.50/.75/.90).

    Construction
    ------------
    * Points are sorted by cumulative probability.
    * Between two adjacent points (v_i, prob_i) and (v_{i+1}, prob_{i+1}) with
      v_{i+1} > v_i, F is LINEAR in x:
          F(x) = prob_i + (prob_{i+1}-prob_i) * (x - v_i)/(v_{i+1}-v_i).
    * If two adjacent points share the same VALUE (a vertical jump), F jumps to
      the higher cumulative prob at that value.

    Tail rule (documented, exact)
    -----------------------------
    FLAT extrapolation beyond the outer quantile VALUES: for x below the smallest
    quantile value F(x) == prob of that smallest point; for x above the largest
    quantile value F(x) == prob of that largest point. F is finally clamped to
    [0, 1]. (So with a p10..p90 grid, F is 0.10 for all x <= v_min and 0.90 for
    all x >= v_max — the tails are flat, NOT extended to 0/1.)

    Degenerate handling
    --------------------
    If all quantile values are equal (a spike), F is a step: 0 for x < the value,
    1 for x >= the value. Returns None if fewer than 1 usable point.
    """
    pts = _clean_points(quantiles)
    if not pts:
        return None

    values = [v for _p, v in pts]
    probs = [p for p, _v in pts]
    v_min, v_max = values[0], values[-1]
    p_min, p_max = probs[0], probs[-1]

    # Degenerate: every value identical -> step function at that value.
    if len({round(v, 12) for v in values}) == 1:
        spike = values[0]

        def _step(x: float) -> float:
            return 0.0 if x < spike else 1.0

        return _step

    def _cdf(x: float) -> float:
        if x <= v_min:
            return _clamp01(p_min)
        if x >= v_max:
            return _clamp01(p_max)
        # locate the bracketing segment
        for i in range(len(pts) - 1):
            v0, v1 = values[i], values[i + 1]
            p0, p1 = probs[i], probs[i + 1]
            if v0 <= x <= v1:
                if v1 <= v0:  # coincident values -> jump to higher prob
                    return _clamp01(p1)
                frac = (x - v0) / (v1 - v0)
                return _clamp01(p0 + (p1 - p0) * frac)
        return _clamp01(p_max)  # unreachable, defensive

    return _cdf


def _clamp01(x: float) -> float:
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x


def crps_numeric(quantiles: dict | None, realized: float | None,
                 grid_n: int = 1024) -> float | None:
    """CRPS via NUMERICAL integration of the Brier-score integrand.

    Method (documented as numerical, not closed-form)
    -------------------------------------------------
    CRPS(F, y) = ∫_{-inf}^{+inf} (F(x) - 1{x >= y})^2 dx.

    We approximate the integral on a fine uniform grid of `grid_n` points spanning
        [ min(quantile_values, realized) - pad , max(quantile_values, realized) + pad ]
    where `pad` = 10% of the point span (min 1.0), so the flat CDF tails and the
    step of the indicator are both captured. The CDF is the piecewise-linear
    `piecewise_cdf` (flat tails). The integrand (F(x) - 1{x>=y})^2 is evaluated at
    each grid node and integrated with the trapezoid rule.

    This numerical form is deliberately robust + verifiable (no reliance on a
    closed-form pinball<->CRPS identity), at the cost of a small discretization
    error controlled by `grid_n`.

    Returns None if fewer than 2 DISTINCT quantile points, or realized missing.
    """
    if realized is None:
        return None
    try:
        y = float(realized)
    except (TypeError, ValueError):
        return None
    if y != y:
        return None

    cdf = piecewise_cdf(quantiles)
    if cdf is None:
        return None
    pts = _clean_points(quantiles)
    if len(_distinct_values(pts)) < 2:
        return None

    values = [v for _p, v in pts]
    lo = min(min(values), y)
    hi = max(max(values), y)
    span = hi - lo
    pad = max(0.10 * span, 1.0)
    a, b = lo - pad, hi + pad
    if b <= a:
        return 0.0

    n = max(int(grid_n), 2)
    h = (b - a) / (n - 1)
    total = 0.0
    prev = None
    for i in range(n):
        x = a + i * h
        f = cdf(x)
        ind = 1.0 if x >= y else 0.0
        val = (f - ind) ** 2
        if prev is not None:
            total += 0.5 * (prev + val) * h  # trapezoid
        prev = val
    return total


def pinball_loss(tau: float | None, predicted_q: float | None,
                 realized: float | None) -> float | None:
    """Standard pinball / quantile loss for one quantile level `tau`:

        L = (realized - pred) * tau            if realized >= pred
          = (pred - realized) * (1 - tau)      otherwise

    None-safe on any missing input.
    """
    if tau is None or predicted_q is None or realized is None:
        return None
    try:
        t = float(tau)
        pred = float(predicted_q)
        y = float(realized)
    except (TypeError, ValueError):
        return None
    if y >= pred:
        return (y - pred) * t
    return (pred - y) * (1.0 - t)


def avg_pinball(quantiles: dict | None, realized: float | None) -> float | None:
    """Mean pinball loss over all available (tau, quantile) pairs. None if no
    usable pairs or realized missing."""
    if realized is None:
        return None
    pts = _clean_points(quantiles)
    if not pts:
        return None
    losses = []
    for prob, val in pts:
        pl = pinball_loss(prob, val, realized)
        if pl is not None:
            losses.append(pl)
    if not losses:
        return None
    return sum(losses) / len(losses)


def coverage_hit(p_low: float | None, p_high: float | None,
                 realized: float | None) -> bool | None:
    """True iff p_low <= realized <= p_high. None-safe."""
    if p_low is None or p_high is None or realized is None:
        return None
    try:
        lo, hi, y = float(p_low), float(p_high), float(realized)
    except (TypeError, ValueError):
        return None
    if hi < lo:
        lo, hi = hi, lo
    return lo <= y <= hi


def interval_score(p_low: float | None, p_high: float | None,
                   realized: float | None, alpha: float = 0.2) -> float | None:
    """Gneiting-Raftery interval score for a central (1-alpha) prediction
    interval [p_low, p_high]:

        IS = (p_high - p_low)
           + (2/alpha) * max(0, p_low - realized)
           + (2/alpha) * max(0, realized - p_high)

    Lower is better. Inside the interval -> just the width; outside adds a
    linear miss penalty scaled by 2/alpha. Default alpha=0.2 matches an
    80% interval (p10..p90). None-safe.
    """
    if p_low is None or p_high is None or realized is None:
        return None
    try:
        lo, hi, y, a = float(p_low), float(p_high), float(realized), float(alpha)
    except (TypeError, ValueError):
        return None
    if hi < lo:
        lo, hi = hi, lo
    if a <= 0:
        return None
    width = hi - lo
    below = max(0.0, lo - y)
    above = max(0.0, y - hi)
    return width + (2.0 / a) * below + (2.0 / a) * above


def directional_hit(predicted_median: float | None, spot: float | None,
                    realized_return: float | None) -> bool | None:
    """True iff the sign of the implied return (median/spot - 1) matches the sign
    of the realized return. Zero implied return is treated as sign 0 and only
    'hits' a zero realized return. None-safe."""
    if predicted_median is None or spot is None or realized_return is None:
        return None
    try:
        med, sp, rr = float(predicted_median), float(spot), float(realized_return)
    except (TypeError, ValueError):
        return None
    if sp <= 0:
        return None
    implied = med / sp - 1.0
    return _sign(implied) == _sign(rr)


def _sign(x: float) -> int:
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


def signed_error_pct(predicted_median: float | None, spot: float | None,
                     realized_return: float | None) -> float | None:
    """Implied return minus realized return, in return units (a fraction, e.g.
    0.05 = 5 percentage points too high). Positive = the forecast implied MORE
    upside than realized (bias). None-safe."""
    if predicted_median is None or spot is None or realized_return is None:
        return None
    try:
        med, sp, rr = float(predicted_median), float(spot), float(realized_return)
    except (TypeError, ValueError):
        return None
    if sp <= 0:
        return None
    implied = med / sp - 1.0
    return implied - rr


def converge_quantiles(quantiles: dict | None, spot: float | None,
                       kappa: float | None) -> dict | None:
    """RE-CENTER a fair-value quantile set into an EXPECTED-PRICE quantile set by
    mapping the valuation gap to an expected return via a convergence rate `kappa`.

    The diagnosis (2026-07-05): the engine emits a FAIR VALUE (a price level well
    above spot on average), but the harness scores it as if it were a 365d RETURN
    forecast -> a systematic bullish bias. The dispersion (width) and the direction
    are OK; only the CENTER is wrong as a return forecast. This transform pulls the
    whole distribution toward spot so the median maps to an expected price, while
    PRESERVING the width by design (width OK, center wrong).

    Transform (a pure TRANSLATION — every quantile shifted by the same amount)
    -------------------------------------------------------------------------
        gap   = p50/spot - 1                         # the fair-value gap vs spot
        shift = (kappa - 1.0) * (p50 - spot)         # = spot*(1+kappa*gap) - p50
        q_new = q + shift    for EVERY quantile key

    So the new median = p50 + shift = spot*(1 + kappa*gap), and because every
    quantile is shifted by the SAME `shift`, the spread (e.g. p90 - p10) is
    UNCHANGED. This is a RE-CENTERING (fair-value -> expected-price), not a
    re-shaping.

    Special cases
    -------------
    * kappa == 1.0  -> shift == 0 -> IDENTITY (the same values returned).
    * kappa == 0.2  -> pulls every quantile down by 0.8*(p50-spot); new median is
      spot*(1 + 0.2*gap); width preserved.
    * No p50 (or nearest-median quantile) available, or spot <= 0, or non-finite
      inputs -> return the input UNCHANGED (None-safe; never raises).

    Positivity clamp
    ----------------
    After a large downshift a low-tail quantile could go <= 0 (prices cannot be
    non-positive). Each transformed quantile is clamped up to a small positive
    floor `max(q_new, 0.01*spot)`. The clamp is applied to the LOW tail only where
    needed and the resulting quantile set is RE-SORTED by cumulative probability so
    monotonicity of the sorted quantiles is preserved.
    """
    if not quantiles or not isinstance(quantiles, dict):
        return quantiles
    try:
        sp = float(spot) if spot is not None else None
    except (TypeError, ValueError):
        return quantiles
    if sp is None or sp <= 0 or sp != sp:
        return quantiles
    if kappa is None:
        return quantiles
    try:
        k = float(kappa)
    except (TypeError, ValueError):
        return quantiles
    if k != k:  # NaN
        return quantiles

    # Identity fast-path: kappa == 1.0 -> no shift -> return input unchanged.
    if k == 1.0:
        return quantiles

    # Find the median (p50) or, if absent, the median-most available quantile
    # (the key whose cumulative prob is closest to 0.50).
    p50 = quantiles.get("p50")
    if p50 is None:
        best_key = None
        best_dist = None
        for key in _PROB_BY_KEY:
            if quantiles.get(key) is None:
                continue
            d = abs(_PROB_BY_KEY[key] - 0.50)
            if best_dist is None or d < best_dist:
                best_dist = d
                best_key = key
        if best_key is None:
            return quantiles
        p50 = quantiles.get(best_key)
    try:
        median = float(p50)
    except (TypeError, ValueError):
        return quantiles
    if median != median:  # NaN
        return quantiles

    shift = (k - 1.0) * (median - sp)
    if shift != shift:  # NaN guard
        return quantiles

    floor = 0.01 * sp
    out: dict = {}
    for key, val in quantiles.items():
        if key not in _PROB_BY_KEY or val is None:
            # pass through non-quantile / missing keys untouched
            out[key] = val
            continue
        try:
            fv = float(val)
        except (TypeError, ValueError):
            out[key] = val
            continue
        if fv != fv:  # NaN
            out[key] = val
            continue
        q_new = fv + shift
        if q_new < floor:  # positivity clamp on the (low) tail
            q_new = floor
        out[key] = q_new

    # Re-sort the recognized quantile keys by cumulative probability so that,
    # after clamping the low tail, the values remain monotone non-decreasing in
    # probability (a clamp can only RAISE a low quantile, never break the top).
    q_keys = [key for key in _PROB_BY_KEY if key in out and out[key] is not None]
    # keys carry non-numeric pass-throughs guarded above; collect numeric ones
    numeric = []
    for key in q_keys:
        try:
            numeric.append((key, float(out[key])))
        except (TypeError, ValueError):
            numeric = None
            break
    if numeric:
        # sort keys by their nominal cumulative prob, sort values ascending, and
        # re-pair -> guarantees monotone-by-probability after the clamp.
        keys_by_prob = sorted((k2 for k2, _ in numeric),
                              key=lambda kk: _PROB_BY_KEY[kk])
        vals_sorted = sorted(v for _, v in numeric)
        for key, v in zip(keys_by_prob, vals_sorted):
            out[key] = v

    return out


def momentum_distribution(spot: float | None,
                          trailing_12m_return: float | None,
                          trailing_daily_vol: float | None,
                          horizon_days: int = 365) -> dict | None:
    """Momentum-as-a-DISTRIBUTION baseline: a normal band centered on the
    momentum-projected price with a sqrt-of-time-scaled width.

    This upgrades the old point-only momentum baseline (median-only → no CRPS /
    coverage / interval score) into a full quantile forecast, so the engine can
    be scored against it with the SAME proper-scoring metrics. It answers "is the
    engine's distribution better than just extrapolating trailing return with a
    trailing-vol band?".

    Construction (absolute price levels)
    ------------------------------------
        median  = spot * (1 + trailing_12m_return)
        sigma_h = trailing_daily_vol * sqrt(horizon_days * 252/365) * spot
          (daily vol scales to the horizon by the sqrt of the number of TRADING
           days it spans; a calendar `horizon_days` window contains
           horizon_days * (252/365) trading days, so the sqrt-of-time random-walk
           step count is sqrt(horizon_days * 252/365). For a 365-day horizon this
           is sqrt(252) ≈ 15.9 daily steps, i.e. the annualization factor.)
        p10 = median − 1.2816 * sigma_h
        p90 = median + 1.2816 * sigma_h

    Returns {"p10","p50","p90"} in absolute price space, or None on any
    degenerate / missing input (None spot/return/vol, spot<=0, negative vol,
    non-finite result). Never raises.
    """
    if spot is None or trailing_12m_return is None or trailing_daily_vol is None:
        return None
    try:
        sp = float(spot)
        r = float(trailing_12m_return)
        dv = float(trailing_daily_vol)
        h = float(horizon_days)
    except (TypeError, ValueError):
        return None
    if sp <= 0 or dv < 0 or h <= 0:
        return None
    if any(x != x for x in (sp, r, dv, h)):  # NaN guard
        return None

    median = sp * (1.0 + r)
    # daily vol -> horizon vol via sqrt-of-time (trading-day scaling), in price.
    sigma_h = dv * math.sqrt(h * (_TRADING_DAYS_PER_YEAR / 365.0)) * sp
    if sigma_h != sigma_h or sigma_h < 0:  # NaN / degenerate
        return None
    p10 = median - _Z_P90 * sigma_h
    p90 = median + _Z_P90 * sigma_h
    if any(v != v for v in (median, p10, p90)):
        return None
    return {"p10": p10, "p50": median, "p90": p90}
