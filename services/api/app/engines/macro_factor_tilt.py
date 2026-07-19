# app/engines/macro_factor_tilt.py
"""Productionized Layer A — the deterministic macro-factor cross-sectional tilt.

Validated in research (`app/evals/macro_factor_backtest`): a name's PIT macro
factor betas dotted with regime-conditioned premia fit walk-forward over the
universe beats and adds to momentum (clean 90d net L/S Sharpe ~0.81 alone, memo-
rization-free). This engine computes that tilt for a LIVE anchor and persists it:

  1. per-name macro factor betas as-of now (weekly OLS on the deep FRED factor
     panel; VIX dropped — the P1 robustness sweep showed removing it helps);
  2. a ridge of realized 90d return on those betas, fit ONLY on past resolved
     quarterly anchors (no look-ahead), = the regime-conditioned premia;
  3. apply to current betas → raw expected-return tilt → cross-sectional z.

Additive + deterministic + defensive (returns {"ok": ...}, never raises). Nothing
in the live forecaster reads it until a seat/reader is explicitly enabled. Batch
entry: `run_macro_factor_tilt()`; per-symbol read: `fetch_macro_factor_tilt()`.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .expectations import common

log = logging.getLogger(__name__)

MACRO_FACTOR_TILT_ENABLED = os.getenv("MACRO_FACTOR_TILT_ENABLED", "1").lower() in ("1", "true", "yes")
_HORIZON = 90
_RIDGE_ALPHA = 5.0
_MIN_TRAIN = 200


def _factors_prod():
    from ..evals import factor_panel as fpanel
    return tuple(f for f in fpanel.FACTORS if f != "vol")   # drop VIX (P1 robustness)


def _regime_tag(factor_cache, as_of_dt=None) -> str:
    """Lightweight current-regime descriptor from recent factor innovations.

    `as_of_dt` truncates each series to points <= as_of. REQUIRED for historical recompute:
    without it `series[-60:]` reads the most RECENT points and leaks post-anchor macro state.
    """
    try:
        from ..evals import factor_panel as fpanel
        parts = []
        # rate trend + credit direction over the last ~12 weeks
        for f, up, dn in (("rate_10y", "rates_up", "rates_dn"),
                          ("credit", "credit_wide", "credit_tight")):
            series = factor_cache.get(f) or []
            if as_of_dt is not None:
                series = [(d, v) for (d, v) in series if common._to_dt(str(d)) is not None
                          and common._to_dt(str(d)) <= as_of_dt]
            if len(series) >= 2:
                recent = [v for _, v in series[-60:]]
                chg = (recent[-1] - recent[0]) if len(recent) >= 2 else 0.0
                parts.append(up if chg > 0 else dn)
        return "|".join(parts) or "unknown"
    except Exception:
        return "unknown"


def run_macro_factor_tilt(symbols: list[str] | None = None, region: str = "us",
                          as_of: str | None = None) -> dict:
    """Compute + persist the macro-factor tilt for `symbols` (default: research universe).

    `as_of` (YYYY-MM-DD) recomputes the tilt AS IT WOULD HAVE BEEN at a past date — the tilt is
    fully deterministic from prices + FRED, so unlike the other independent sources it can be
    reconstructed for any historical anchor (A3b). PIT correctness when as_of is set:
      - training anchors are filtered to those RESOLVED BY as_of (not by today's latest price),
      - betas are computed as-of that date,
      - the regime tag truncates its factor series at as_of.
    Passing as_of=None preserves the original "compute for now" behaviour exactly.
    """
    if not MACRO_FACTOR_TILT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        from ..evals import factor_panel as fpanel
        from ..evals import macro_betas as mb
        from ..evals import quant_signals as qs
        from ..evals.macro_factor_backtest import _ridge_fit, _ridge_pred, _zmap, extended_anchors
        from ..evals import research_config as rc

        factors = _factors_prod()
        symbols = [s.upper() for s in (symbols or rc.EXPANDED_UNIVERSE)]
        eng = get_engine()
        with eng.connect() as conn:
            price_cache = {s: qs.load_price_series(conn, s, region) for s in symbols}
            factor_cache = fpanel.load_factor_cache(conn, region)
        latest = max((s[-1][0] for s in price_cache.values() if s), default=None)
        if latest is None:
            return {"ok": False, "error": "no_price_history"}

        # training pairs from PAST resolved quarterly anchors (no look-ahead).
        # For a historical recompute the cutoff is `as_of`, NOT today's latest price — otherwise
        # we would train on outcomes that had not happened yet at the anchor.
        cutoff = common._to_dt(as_of) if as_of else latest
        if cutoff is None:
            return {"ok": False, "error": f"bad_as_of:{as_of}"}
        train_anchors = [a for a in extended_anchors()
                         if (common._to_dt(a) is not None
                             and common._to_dt(a) + timedelta(days=_HORIZON) <= cutoff)]
        X, y = [], []
        for a in train_anchors:
            betas_a = mb.betas_for_universe(None, symbols=symbols, as_of=a, price_cache=price_cache,
                                            factor_cache=factor_cache, factors=factors)
            adt = common._to_dt(a)
            for sym, bvec in betas_a.items():
                series = price_cache.get(sym)
                if not series:
                    continue
                spot = qs._asof(series, adt)
                fut = qs._asof(series, adt + timedelta(days=_HORIZON))
                if spot and fut and spot > 0:
                    X.append([bvec.get(f, 0.0) for f in factors])
                    y.append(fut / spot - 1.0)
        if len(y) < _MIN_TRAIN:
            return {"ok": False, "error": f"insufficient_train_rows:{len(y)}"}
        model = _ridge_fit(X, y, _RIDGE_ALPHA)

        # betas as-of the target date (latest, or the historical anchor) + predict
        as_of_str = as_of if as_of else str(latest)[:10]
        cur_betas = mb.betas_for_universe(None, symbols=symbols, as_of=as_of_str, price_cache=price_cache,
                                          factor_cache=factor_cache, factors=factors)
        raw = {sym: _ridge_pred(model, [bvec.get(f, 0.0) for f in factors])
               for sym, bvec in cur_betas.items()}
        z = _zmap(raw)
        regime = _regime_tag(factor_cache, as_of_dt=(cutoff if as_of else None))

        # persist (idempotent per as_of so a backfill can be re-run safely)
        with eng.connect() as conn:
            conn.execute(text("""
                DELETE FROM macro_factor_tilt
                 WHERE region = :r AND as_of = :aof AND model_version = 'macro_factor_tilt:v1'
                   AND symbol = ANY(:syms)
            """), {"r": region, "aof": as_of_str, "syms": list(raw.keys())})
            for sym in raw:
                conn.execute(text("""
                    INSERT INTO macro_factor_tilt
                      (symbol, region, run_ts, as_of, tilt_z, tilt_raw, regime, betas_json, model_version)
                    VALUES (:sym, :r, now(), :aof, :tz, :tr, :rg, :bj, 'macro_factor_tilt:v1')
                """), {"sym": sym, "r": region, "aof": as_of_str,
                       "tz": z.get(sym), "tr": raw.get(sym), "rg": regime,
                       "bj": json.dumps({k: round(v, 5) for k, v in cur_betas[sym].items()})})
            conn.commit()
        return {"ok": True, "count": len(raw), "as_of": as_of_str, "regime": regime,
                "train_rows": len(y), "factors": list(factors)}
    except Exception as e:
        log.exception("run_macro_factor_tilt failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_macro_factor_tilt(symbol: str, region: str = "us") -> dict | None:
    """Latest persisted macro-factor tilt for one symbol. None on missing/failure."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT symbol, tilt_z, tilt_raw, regime, as_of, run_ts
                  FROM macro_factor_tilt
                 WHERE symbol = :s AND region = :r
                 ORDER BY run_ts DESC LIMIT 1
            """), {"s": symbol.upper(), "r": region}).fetchone()
        return dict(row._mapping) if row else None
    except Exception as e:
        log.warning("fetch_macro_factor_tilt(%s) failed: %s", symbol, e)
        return None
