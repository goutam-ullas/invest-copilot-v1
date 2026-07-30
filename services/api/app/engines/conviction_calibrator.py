# app/engines/conviction_calibrator.py
"""Map a stated conviction onto the probability it has historically earned.

The Lead Analyst stamps every verdict with a conviction from 0-100. Measured
against realized benchmark-relative outcomes on the first resolved cohort, that
number is systematically ~20 points high: calls stamped ~53 hit 33.5%, calls
stamped ~67 hit 42.1%. The ordering is informative — more conviction really does
mean more hits — but the level is not, and the resulting Brier score (0.284) is
worse than replying "50%" to everything. So the scale carries signal in its
*ranking* and misinformation in its *value*.

Platt scaling is the right shape of fix here: two parameters,

    p_calibrated = sigmoid(a * logit(p_raw) + b)

which can rescale the level and sharpen or flatten the slope while preserving
the ordering. Isotonic regression is more flexible but needs far more
independent data than exists; with two populated conviction buckets it would
trace noise.

The honesty problem this module takes seriously: a map fitted on ONE two-week
cohort scored over ONE three-month window has no demonstrated ability to
generalize to a different regime. In-sample Brier improvement is guaranteed and
therefore worthless as evidence. So:

  * every fit is scored by cross-validation grouped by SYMBOL, so a name's own
    predictions never span train and test;
  * the CV number is stored next to the in-sample one, and the gap is visible;
  * `cv_grouping` records that the CV tests generalization across NAMES, not
    across TIME — with a single cohort, out-of-regime performance is untested
    and cannot be inferred from these numbers;
  * applying the map is gated separately (CONVICTION_CALIBRATION_ENABLED,
    default OFF) behind a minimum cohort count, so nothing user-facing starts
    quoting a single-regime fit as a probability.

Reads `analyst_predictions.excess_return_*` (written by analyst_calibration) and
persists to `conviction_calibration_map`. Never raises.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MODEL_VERSION = "conviction_calibration:v1"

# Computing a map is always safe. APPLYING one to user-facing output is not, so
# it is off until a human turns it on with enough cohorts behind it.
CONVICTION_CALIBRATION_ENABLED = os.getenv("CONVICTION_CALIBRATION_ENABLED", "0").lower() in ("1", "true", "yes")
# A cohort is a distinct CALENDAR MONTH of prediction timestamps, and the fit
# must additionally span a minimum number of days.
#
# The first version counted ISO weeks, and the April 2026 batch presented as
# three "cohorts" (weeks 2, 3, 4) — three consecutive weeks whose 3-month scoring
# windows all ended within days of each other. That is one regime sliced three
# ways, and it cleared a gate meant to require different tape. Counting months
# and requiring a real calendar span makes the gate measure what it was for:
# whether the fit has seen more than one market.
MIN_COHORTS = int(os.getenv("CONVICTION_CALIBRATION_MIN_COHORTS", "3"))
MIN_SPAN_DAYS = int(os.getenv("CONVICTION_CALIBRATION_MIN_SPAN_DAYS", "90"))
MIN_SAMPLE = int(os.getenv("CONVICTION_CALIBRATION_MIN_SAMPLE", "200"))
CV_FOLDS = int(os.getenv("CONVICTION_CALIBRATION_CV_FOLDS", "5"))

_EPS = 1e-6


def _logit(p: float) -> float:
    p = min(1.0 - _EPS, max(_EPS, p))
    return math.log(p / (1.0 - p))


def _sigmoid(z: float) -> float:
    # Branch to avoid overflow on large |z|.
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _brier(probs, ys) -> float | None:
    if not probs:
        return None
    return sum((p - y) ** 2 for p, y in zip(probs, ys)) / len(probs)


# Platt parameters outside this box do not describe a usable probability map
# (they saturate every input to 0 or 1), so the search is confined to it. This
# also keeps the Newton iteration from overflowing on near-separable data, where
# the unconstrained MLE runs off to infinity.
_PARAM_BOUND = 10.0


def _fit_platt(x: list[float], y: list[float], iters: int = 60) -> tuple[float, float]:
    """Two-parameter logistic fit on [logit(p_raw), 1] — numpy only.

    Damped Newton with step halving: the plain Newton step diverges when the
    conviction levels nearly separate the outcomes, which is common in small
    cohorts. Each step is accepted only if it lowers log-loss, and parameters are
    confined to a bounded box. Returns the identity map (1, 0) if nothing beats
    it, so a failed fit degrades to "no calibration" rather than to noise.
    """
    import numpy as np

    X = np.column_stack([np.asarray(x, dtype=float), np.ones(len(x))])
    yv = np.asarray(y, dtype=float)
    if not np.all(np.isfinite(X)) or not np.all(np.isfinite(yv)):
        return 1.0, 0.0

    # numpy's BLAS matmul kernel raises spurious divide-by-zero/overflow FP flags
    # from SIMD padding lanes even when inputs and outputs are entirely finite
    # (verified: X in [0.20, 1.10], result finite and correct). Inputs are checked
    # above and every intermediate is clipped below, so the flags are noise here.
    def neg_log_loss(w: "np.ndarray") -> float:
        z = np.clip(X @ w, -35.0, 35.0)
        p = 1.0 / (1.0 + np.exp(-z))
        p = np.clip(p, 1e-12, 1 - 1e-12)
        return float(-np.sum(yv * np.log(p) + (1 - yv) * np.log(1 - p)))

    with np.errstate(all="ignore"):
        w = np.array([1.0, 0.0])          # start at the identity map
        best_loss = neg_log_loss(w)

        for _ in range(iters):
            z = np.clip(X @ w, -35.0, 35.0)
            p = 1.0 / (1.0 + np.exp(-z))
            grad = X.T @ (p - yv)
            s = np.clip(p * (1.0 - p), 1e-9, None)
            H = X.T @ (X * s[:, None])
            H[0, 0] += 1e-6           # ridge: H is singular if conviction is constant
            H[1, 1] += 1e-6
            try:
                step = np.linalg.solve(H, grad)
            except Exception:
                break
            if not np.all(np.isfinite(step)):
                break

            # Step halving — accept only a genuine improvement.
            improved = False
            t = 1.0
            for _ in range(20):
                cand = np.clip(w - t * step, -_PARAM_BOUND, _PARAM_BOUND)
                loss = neg_log_loss(cand)
                if math.isfinite(loss) and loss <= best_loss - 1e-12:
                    converged = float(np.max(np.abs(cand - w))) < 1e-9
                    w, best_loss = cand, loss
                    improved = not converged
                    break
                t *= 0.5
            if not improved:
                break

    a, b = float(w[0]), float(w[1])
    if not (math.isfinite(a) and math.isfinite(b)):
        return 1.0, 0.0
    return a, b


def _apply(a: float, b: float, p_raw: float) -> float:
    return _sigmoid(a * _logit(p_raw) + b)


def _load_outcomes(conn, region: str, horizon_days: int) -> list[dict]:
    """(conviction, hit, symbol, cohort) for every scoreable prediction."""
    from .analyst_calibration import _HORIZON_DAYS, _is_hit, _coerce_int_defensive

    label = next((k for k, v in _HORIZON_DAYS.items() if v == horizon_days), None)
    if label is None:
        return []
    col = f"excess_return_{label}"
    try:
        rows = conn.execute(text(f"""
            SELECT conviction, predicted_view, {col}, symbol, run_ts
            FROM analyst_predictions
            WHERE region = :reg AND conviction IS NOT NULL AND {col} IS NOT NULL
        """), {"reg": region}).fetchall()
    except Exception as e:
        log.warning("conviction outcomes unavailable: %s", e)
        return []

    out = []
    for conviction, view, excess, symbol, run_ts in rows:
        c = _coerce_int_defensive(conviction)
        if c is None:
            continue
        try:
            x = float(excess)
        except (TypeError, ValueError):
            continue
        ts = str(run_ts)
        out.append({
            "p_raw": min(1.0, max(0.0, c / 100.0)),
            "conviction": c,
            "hit": 1.0 if _is_hit(view, x) else 0.0,
            "symbol": str(symbol),
            # Calendar month, not ISO week — consecutive weeks inside one month
            # share a regime and must not count as separate cohorts.
            "cohort": ts[:7],
            "run_ts": ts,
        })
    return out


def fit_conviction_calibration(region: str = "us", horizon_days: int = 63) -> dict:
    """Fit and persist a conviction→probability map. Computing is always allowed;
    whether anything USES the result is a separate, gated decision."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            data = _load_outcomes(conn, region, horizon_days)
            if len(data) < MIN_SAMPLE:
                return {"ok": True, "skipped": True, "reason": "insufficient_sample",
                        "n": len(data), "min_sample": MIN_SAMPLE}

            p_raw = [d["p_raw"] for d in data]
            ys = [d["hit"] for d in data]
            x = [_logit(p) for p in p_raw]

            brier_raw = _brier(p_raw, ys)
            brier_const50 = _brier([0.5] * len(ys), ys)

            # In-sample fit (what gets persisted and would be applied).
            a, b = _fit_platt(x, ys)
            brier_in = _brier([_apply(a, b, p) for p in p_raw], ys)

            # Cross-validated fit, grouped by symbol: a name's predictions are
            # highly correlated, so letting them straddle the split would leak.
            symbols = sorted({d["symbol"] for d in data})
            fold_of = {s: i % CV_FOLDS for i, s in enumerate(symbols)}
            cv_probs: list[float] = []
            cv_ys: list[float] = []
            for f in range(CV_FOLDS):
                tr = [i for i, d in enumerate(data) if fold_of[d["symbol"]] != f]
                te = [i for i, d in enumerate(data) if fold_of[d["symbol"]] == f]
                if len(tr) < 30 or not te:
                    continue
                fa, fb = _fit_platt([x[i] for i in tr], [ys[i] for i in tr])
                for i in te:
                    cv_probs.append(_apply(fa, fb, p_raw[i]))
                    cv_ys.append(ys[i])
            brier_cv = _brier(cv_probs, cv_ys)

            cohorts = sorted({d["cohort"] for d in data})
            span = conn.execute(text(f"""
                SELECT MIN(run_ts), MAX(run_ts) FROM analyst_predictions
                WHERE region = :reg AND conviction IS NOT NULL
                  AND excess_return_{'3m' if horizon_days == 63 else ('6m' if horizon_days == 126 else '12m')} IS NOT NULL
            """), {"reg": region}).fetchone()

            # Calendar span of the fit — a month count alone can still be three
            # adjacent weeks straddling a month boundary.
            span_days = None
            try:
                stamps = sorted(d["run_ts"][:10] for d in data if d.get("run_ts"))
                if stamps:
                    d0 = datetime.fromisoformat(stamps[0])
                    d1 = datetime.fromisoformat(stamps[-1])
                    span_days = (d1 - d0).days
            except Exception:
                span_days = None

            enough_cohorts = len(cohorts) >= MIN_COHORTS
            enough_span = span_days is not None and span_days >= MIN_SPAN_DAYS
            activate = enough_cohorts and enough_span

            notes = json.dumps({
                "cohorts": cohorts,
                "span_days": span_days,
                "activation": {
                    "activated": activate,
                    "enough_cohorts": enough_cohorts,
                    "enough_span": enough_span,
                    "min_cohorts": MIN_COHORTS,
                    "min_span_days": MIN_SPAN_DAYS,
                },
                "interpretation": (
                    "Ordering of conviction is informative; the level is ~20pts high. "
                    "CV is grouped by symbol, so it tests generalization across NAMES, "
                    "not across TIME. Activation additionally requires several calendar "
                    "months AND a real span, because predictions made days apart share a "
                    "regime no matter how many buckets they fall into."
                ),
            })

            now_ts = datetime.now(timezone.utc).isoformat()
            conn.execute(text("""
                INSERT INTO conviction_calibration_map
                    (version, method, region, time_horizon_days, param_a, param_b,
                     fit_n, fit_cohorts, fit_start, fit_end,
                     brier_raw, brier_const50, brier_calibrated_insample,
                     brier_calibrated_cv, cv_folds, cv_grouping, is_active, notes, created_at)
                VALUES (:v, :m, :reg, :days, :a, :b, :n, :nc, :fs, :fe,
                        :braw, :b50, :bin, :bcv, :folds, :grp, :active, :notes, :ts)
            """), {
                "v": MODEL_VERSION, "m": "platt", "reg": region, "days": horizon_days,
                "a": round(a, 6), "b": round(b, 6), "n": len(data), "nc": len(cohorts),
                "fs": str(span[0]) if span and span[0] else None,
                "fe": str(span[1]) if span and span[1] else None,
                "braw": round(brier_raw, 5) if brier_raw is not None else None,
                "b50": round(brier_const50, 5) if brier_const50 is not None else None,
                "bin": round(brier_in, 5) if brier_in is not None else None,
                "bcv": round(brier_cv, 5) if brier_cv is not None else None,
                "folds": CV_FOLDS, "grp": "symbol",
                # Requires several calendar months AND a real span — see above.
                "active": activate,
                "notes": notes, "ts": now_ts,
            })
            if activate:
                # Only one map may be active per (region, horizon).
                conn.execute(text("""
                    UPDATE conviction_calibration_map
                    SET is_active = :inactive
                    WHERE region = :reg AND time_horizon_days = :days
                      AND created_at < :ts
                """), {"inactive": False if conn.engine.dialect.name != "sqlite" else 0,
                       "reg": region, "days": horizon_days, "ts": now_ts})
            conn.commit()

        # What the map does to a few stated convictions, for eyeballing.
        examples = {str(c): round(_apply(a, b, c / 100.0) * 100, 1) for c in (30, 50, 60, 70, 80, 90)}

        return {
            "ok": True, "method": "platt", "param_a": round(a, 6), "param_b": round(b, 6),
            "n": len(data), "cohorts": len(cohorts), "cohort_labels": cohorts,
            "brier_raw": round(brier_raw, 5) if brier_raw is not None else None,
            "brier_const50": round(brier_const50, 5) if brier_const50 is not None else None,
            "brier_calibrated_insample": round(brier_in, 5) if brier_in is not None else None,
            "brier_calibrated_cv": round(brier_cv, 5) if brier_cv is not None else None,
            "activated": activate,
            "span_days": span_days,
            "min_cohorts": MIN_COHORTS,
            "min_span_days": MIN_SPAN_DAYS,
            "raw_to_calibrated": examples,
        }
    except Exception as e:
        log.exception("fit_conviction_calibration failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_active_map(region: str = "us", horizon_days: int = 63) -> dict | None:
    """Newest activated map for this region/horizon, or None."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT param_a, param_b, fit_n, fit_cohorts, brier_calibrated_cv, version
                FROM conviction_calibration_map
                WHERE region = :reg AND time_horizon_days = :days AND is_active = :active
                ORDER BY created_at DESC, id DESC LIMIT 1
            """), {"reg": region, "days": horizon_days,
                   "active": True if conn.engine.dialect.name != "sqlite" else 1}).fetchone()
        if not row:
            return None
        return {"param_a": row[0], "param_b": row[1], "fit_n": row[2],
                "fit_cohorts": row[3], "brier_cv": row[4], "version": row[5]}
    except Exception as e:
        log.warning("get_active_map failed: %s", e)
        return None


def calibrate_conviction(
    raw_conviction, region: str = "us", horizon_days: int = 63
) -> float | None:
    """Stated conviction → historically-earned probability, as 0-100.

    Returns the input unchanged when calibration is disabled or no activated map
    exists. That is deliberate: showing a raw, known-overconfident number is bad,
    but silently swapping in a single-regime fit and presenting it as measured
    truth is worse. Flipping this on is a decision, not a default.
    """
    from .analyst_calibration import _coerce_int_defensive

    c = _coerce_int_defensive(raw_conviction)
    if c is None:
        return None
    if not CONVICTION_CALIBRATION_ENABLED:
        return float(c)
    m = get_active_map(region, horizon_days)
    if not m or m.get("param_a") is None or m.get("param_b") is None:
        return float(c)
    try:
        return round(_apply(float(m["param_a"]), float(m["param_b"]), min(1.0, max(0.0, c / 100.0))) * 100, 1)
    except Exception:
        return float(c)


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(fit_conviction_calibration(), indent=2))
