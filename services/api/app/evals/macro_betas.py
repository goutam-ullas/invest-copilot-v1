# app/evals/macro_betas.py
"""P1 — per-name MACRO FACTOR LOADINGS, recomputed point-in-time.

The prod `macro_sensitivities` table is snapshot-only (delete+reinsert, no vintage),
so it cannot be replayed in a backtest. This module recomputes each name's macro
factor betas AS-OF any anchor: a weekly-change multivariate OLS of the name's weekly
returns on the deep PIT factor innovations from `factor_panel`. Deterministic, PIT
(only price + factor data dated <= as_of is used). No LLM.

  beta_i = argmin || r_i(weekly)  -  X(weekly factor innovations) · beta ||^2

Returns {factor: beta} + r2 + n_obs, or None if too little history.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from . import factor_panel as fpanel
from .quant_signals import load_price_series, _asof as _price_asof

log = logging.getLogger(__name__)

MIN_OBS = 52          # >= 1y of weekly obs required
DEFAULT_LOOKBACK = 156  # 3y rolling window


def _name_weekly_returns(series: list[tuple[Any, float]], weeks: list[Any]) -> dict[Any, float]:
    """{week: name weekly return over [week-7, week]} aligned to the factor weeks.

    Binary-search as-of lookup (series ascending) — hot path.
    """
    import bisect
    dates = [d for d, _ in series]
    vals = [v for _, v in series]

    def asof(t):
        i = bisect.bisect_right(dates, t) - 1
        return vals[i] if i >= 0 else None

    out: dict[Any, float] = {}
    for wk in weeks:
        p1 = asof(wk)
        p0 = asof(wk - timedelta(days=7))
        if p1 and p0 and p0 > 0:
            out[wk] = p1 / p0 - 1.0
    return out


def name_betas(conn, *, symbol: str, as_of, frame: dict[str, dict[Any, float]] | None = None,
               price_series: list[tuple[Any, float]] | None = None,
               lookback_weeks: int = DEFAULT_LOOKBACK, region: str = "us"
               ) -> dict[str, Any] | None:
    """PIT macro factor betas for one (symbol, as_of).

    `frame` (factor_panel.factor_frame output) and `price_series` (from
    load_price_series) can be passed in to avoid per-symbol DB reads.
    Returns {"betas": {factor: b}, "r2": float, "n": int} or None.
    """
    try:
        import numpy as np
    except Exception:
        return None
    if isinstance(as_of, str):
        as_of = fpanel.common._to_dt(as_of)
    if frame is None:
        frame = fpanel.factor_frame(conn, as_of=as_of, lookback_weeks=lookback_weeks, region=region)
    factors = [f for f in fpanel.FACTORS if frame.get(f)]
    if len(factors) < 2:
        return None
    common = sorted(set.intersection(*[set(frame[f]) for f in factors]))
    if len(common) < MIN_OBS:
        return None
    series = price_series if price_series is not None else load_price_series(conn, symbol, region)
    if not series:
        return None
    ret = _name_weekly_returns(series, common)
    weeks = [wk for wk in common if wk in ret]
    if len(weeks) < MIN_OBS:
        return None
    X = np.array([[frame[f][wk] for f in factors] for wk in weeks], dtype=float)
    y = np.array([ret[wk] for wk in weeks], dtype=float)
    # standardize columns (so betas are comparable across factors), add intercept
    mu = X.mean(axis=0)
    sd = X.std(axis=0)
    sd[sd == 0] = 1.0
    Xs = (X - mu) / sd
    A = np.column_stack([np.ones(len(weeks)), Xs])
    try:
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    except Exception:
        return None
    yhat = A @ coef
    ss_res = float(((y - yhat) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum()) or 1.0
    r2 = 1.0 - ss_res / ss_tot
    betas = {f: float(coef[i + 1]) for i, f in enumerate(factors)}   # standardized betas
    return {"betas": betas, "r2": r2, "n": len(weeks)}


def betas_for_universe(conn, *, symbols: list[str], as_of, lookback_weeks: int = DEFAULT_LOOKBACK,
                       region: str = "us",
                       price_cache: dict[str, list] | None = None,
                       factor_cache: dict[str, list] | None = None,
                       factors: tuple[str, ...] | list[str] | None = None
                       ) -> dict[str, dict[str, float]]:
    """{symbol: {factor: beta}} for all names at one anchor (frame computed once).

    Pass price_cache ({SYM: series}) + factor_cache to run fully in-memory.
    Pass `factors` (subset) for leave-one-out ablations.
    """
    frame = fpanel.factor_frame(conn, as_of=as_of, lookback_weeks=lookback_weeks,
                                region=region, cache=factor_cache, factors=factors)
    out: dict[str, dict[str, float]] = {}
    for sym in symbols:
        ps = (price_cache or {}).get(sym.upper())
        res = name_betas(conn, symbol=sym, as_of=as_of, frame=frame, price_series=ps,
                         lookback_weeks=lookback_weeks, region=region)
        if res and res.get("betas"):
            out[sym.upper()] = res["betas"]
    return out
