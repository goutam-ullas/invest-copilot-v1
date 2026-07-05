"""Conditioned-convergence analysis — the FAST analysis off the feature cache.

Context (2026-07-06)
--------------------
The UNCONDITIONAL center model `realized = kappa * gap` is validated OOS
(kappa ~0.12, beats center-on-spot by ~7% MSE). Conditioning test #1 (price
momentum, OLS, n~130) was a NULL: the conditioned model overfit
(train-supportive, OOS-worse). The hypothesis was NOT disproven — it was
UNDER-POWERED (small n, no regularization, weakest signal). This module gives it
a FAIR test:

  * a bigger cached universe (via scripts/collect_backtest_features.py),
  * RIDGE regularization (shrinks the interaction coefficients),
  * a proper THREE-WAY split (train / validation / test) with the ridge alpha
    SELECTED on validation and the TEST fold touched exactly once,
  * RANK-IC (Spearman) reported ALONGSIDE MSE + bias — the key metric for a
    return RANKER (does it order winners above losers?).

Model A (unconditional):  realized = k * gap
Model B (conditioned):    realized = k0*gap + Σ_j kj * (gap * signal_j_z)
    where signal_j_z is the CROSS-SECTIONAL z-score of signal j WITHIN each
    anchor cohort (so a name is standardized only vs its own anchor peers — no
    look-ahead across time, and level drift between anchors is removed).

ENGINE UNTOUCHED: pure analysis over the cache. No engine path is imported or
mutated. Everything is None-safe / never-raises; a record missing a signal is
skipped for models that need that signal (n reported per model).

Formulas
--------
RIDGE (closed form, no intercept — the design is gap-anchored interaction terms):
    beta = (XᵀX + alpha·I)⁻¹ Xᵀ y
alpha=0 recovers OLS; larger alpha shrinks beta toward 0.

RANK-IC (Spearman rank correlation):
    rank both pred and realized, then take the Pearson correlation of the ranks.
    +1 = predictions order outcomes perfectly; -1 = perfectly reversed; ~0 =
    no ordering information. Ties get average ranks.
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Cache loader
# ---------------------------------------------------------------------------
def load_features(conn, region: str = "us") -> list[dict]:
    """Load all cached feature rows for `region` from xe_backtest_features.
    Returns [] if the table is missing / empty. Never raises."""
    try:
        rows = conn.execute(text("""
            SELECT symbol, anchor, region, gap, price_mom, earn_surprise_mom,
                   realized_365d
            FROM xe_backtest_features
            WHERE region = :reg
            ORDER BY anchor ASC, symbol ASC
        """), {"reg": region}).fetchall()
    except Exception as e:
        log.warning("load_features failed (table missing?): %s", e)
        return []
    out: list[dict] = []
    for r in rows:
        m = r._mapping
        out.append({
            "symbol": m["symbol"], "anchor": m["anchor"], "region": m["region"],
            "gap": _as_float(m["gap"]),
            "price_mom": _as_float(m["price_mom"]),
            "earn_surprise_mom": _as_float(m["earn_surprise_mom"]),
            "realized_365d": _as_float(m["realized_365d"]),
        })
    return out


def _as_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # drop NaN


# ---------------------------------------------------------------------------
# Cross-sectional (within-anchor) standardization
# ---------------------------------------------------------------------------
def standardize_within_anchor(records: list[dict], keys: list[str]) -> list[dict]:
    """Attach a z-scored copy `<key>_z` of each signal in `keys`, computed
    CROSS-SECTIONALLY within each anchor cohort (mean/std over the same-anchor
    rows only). A record whose signal is None is left with `<key>_z = None`.

    Rules
    -----
    * The mean/std for anchor A use ONLY rows with that anchor and a non-None
      value for the key (so two anchors with different means both center to ~0).
    * std <= 0 (all equal, or a single usable row) -> every z in that cohort is 0.
    * Returns NEW dicts (the input records are not mutated).
    """
    out = [dict(r) for r in records]
    # group row indices by anchor
    by_anchor: dict[str, list[int]] = {}
    for i, r in enumerate(out):
        by_anchor.setdefault(r.get("anchor"), []).append(i)

    for key in keys:
        zkey = f"{key}_z"
        for _anchor, idxs in by_anchor.items():
            vals = [(i, out[i].get(key)) for i in idxs if out[i].get(key) is not None]
            if not vals:
                for i in idxs:
                    out[i][zkey] = None
                continue
            xs = np.array([v for _i, v in vals], dtype=float)
            mean = float(xs.mean())
            # population std within the cohort; std<=0 -> all z = 0
            std = float(xs.std(ddof=0))
            present = {i for i, _v in vals}
            if std <= 0.0:
                for i in idxs:
                    out[i][zkey] = 0.0 if i in present else None
                continue
            for i in idxs:
                v = out[i].get(key)
                out[i][zkey] = ((float(v) - mean) / std) if v is not None else None
    return out


# ---------------------------------------------------------------------------
# Ridge regression (closed form)
# ---------------------------------------------------------------------------
def ridge_fit(X: Any, y: Any, alpha: float) -> np.ndarray | None:
    """Closed-form ridge coefficients: beta = (XᵀX + alpha·I)⁻¹ Xᵀ y.

    No intercept is added: the design matrix here is composed of gap and
    gap×signal interaction terms, all of which are (near-)zero-mean by
    construction (gap is small; signal_z is exactly zero-mean per anchor), so a
    return of 0 for gap=0 is the intended, physically-correct behavior — an
    intercept would let the model fit a spurious constant return.

    Returns None if X/y are empty, mis-shaped, or the solve fails. alpha=0
    recovers OLS (via a stabilized solve).
    """
    try:
        Xm = np.asarray(X, dtype=float)
        yv = np.asarray(y, dtype=float).reshape(-1)
    except (TypeError, ValueError):
        return None
    if Xm.ndim != 2 or Xm.shape[0] == 0 or Xm.shape[1] == 0:
        return None
    if yv.shape[0] != Xm.shape[0]:
        return None
    try:
        a = max(0.0, float(alpha))
    except (TypeError, ValueError):
        return None
    n_features = Xm.shape[1]
    try:
        A = Xm.T @ Xm + a * np.eye(n_features)
        b = Xm.T @ yv
        # lstsq is robust when A is singular (alpha=0 with collinear columns)
        beta, *_ = np.linalg.lstsq(A, b, rcond=None)
        if not np.all(np.isfinite(beta)):
            return None
        return beta
    except Exception as e:
        log.debug("ridge_fit failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def rank_ic(pred: Any, realized: Any) -> float | None:
    """Spearman rank correlation between predictions and realized outcomes: rank
    both series (average ranks for ties), then Pearson-correlate the ranks.

    The key metric for a return RANKER — does it order winners above losers?
    Returns +1 for monotonically-agreeing, -1 for reversed, ~0 for unrelated.
    None if fewer than 2 paired points or either series is constant (undefined
    correlation). None-safe: pairs where either value is None are dropped."""
    try:
        p = list(pred)
        r = list(realized)
    except TypeError:
        return None
    pairs = [(a, b) for a, b in zip(p, r)
             if a is not None and b is not None]
    if len(pairs) < 2:
        return None
    pa = np.array([a for a, _b in pairs], dtype=float)
    rb = np.array([b for _a, b in pairs], dtype=float)
    if not (np.all(np.isfinite(pa)) and np.all(np.isfinite(rb))):
        # drop non-finite pairs
        mask = np.isfinite(pa) & np.isfinite(rb)
        pa, rb = pa[mask], rb[mask]
        if pa.shape[0] < 2:
            return None
    ra = _rankdata(pa)
    rr = _rankdata(rb)
    if np.std(ra) == 0.0 or np.std(rr) == 0.0:
        return None  # a constant series -> Spearman undefined
    c = np.corrcoef(ra, rr)
    val = float(c[0, 1])
    return val if val == val else None


def _rankdata(a: np.ndarray) -> np.ndarray:
    """Average-rank of each element (ties share the mean of their rank span).
    Mirrors scipy.stats.rankdata's default 'average' method without the dep."""
    a = np.asarray(a, dtype=float)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=float)
    sorted_a = a[order]
    i = 0
    n = len(a)
    while i < n:
        j = i
        while j + 1 < n and sorted_a[j + 1] == sorted_a[i]:
            j += 1
        # ranks i..j (0-based) share the average of the 1-based ranks i+1..j+1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _mse(pred: list[float], realized: list[float]) -> float | None:
    pairs = [(a, b) for a, b in zip(pred, realized)
             if a is not None and b is not None]
    if not pairs:
        return None
    errs = [(a - b) ** 2 for a, b in pairs]
    return sum(errs) / len(errs)


def _bias(pred: list[float], realized: list[float]) -> float | None:
    """Mean signed error (pred − realized). Positive = over-predicts return."""
    pairs = [(a, b) for a, b in zip(pred, realized)
             if a is not None and b is not None]
    if not pairs:
        return None
    return sum(a - b for a, b in pairs) / len(pairs)


# ---------------------------------------------------------------------------
# Model fitting helpers
# ---------------------------------------------------------------------------
def _design_A(recs: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    """Model A design: single column [gap]; target realized_365d. Only rows with
    both present."""
    X, y = [], []
    for r in recs:
        g = r.get("gap")
        rr = r.get("realized_365d")
        if g is None or rr is None:
            continue
        X.append([g])
        y.append(rr)
    return np.array(X, dtype=float), np.array(y, dtype=float)


def _design_B(recs: list[dict], signals: list[str]) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Model B design: columns [gap, gap*sig1_z, gap*sig2_z, ...]; target
    realized_365d. A row is used ONLY if gap, realized, and every requested
    signal's z-score are present. Returns (X, y, used_records)."""
    X, y, used = [], [], []
    for r in recs:
        g = r.get("gap")
        rr = r.get("realized_365d")
        if g is None or rr is None:
            continue
        zs = [r.get(f"{s}_z") for s in signals]
        if any(z is None for z in zs):
            continue
        row = [g] + [g * float(z) for z in zs]
        X.append(row)
        y.append(rr)
        used.append(r)
    return np.array(X, dtype=float), np.array(y, dtype=float), used


def _predict_A(recs: list[dict], beta: np.ndarray) -> tuple[list[float], list[float]]:
    """Predict realized with Model A over recs that have gap+realized. Returns
    (preds, realized) aligned."""
    preds, real = [], []
    for r in recs:
        g = r.get("gap")
        rr = r.get("realized_365d")
        if g is None or rr is None:
            continue
        preds.append(float(beta[0] * g))
        real.append(rr)
    return preds, real


def _predict_B(recs: list[dict], signals: list[str],
               beta: np.ndarray) -> tuple[list[float], list[float]]:
    """Predict realized with Model B over recs with gap+realized+all signal z's.
    Returns (preds, realized) aligned."""
    preds, real = [], []
    for r in recs:
        g = r.get("gap")
        rr = r.get("realized_365d")
        if g is None or rr is None:
            continue
        zs = [r.get(f"{s}_z") for s in signals]
        if any(z is None for z in zs):
            continue
        pred = beta[0] * g + sum(beta[j + 1] * g * float(zs[j])
                                 for j in range(len(signals)))
        preds.append(float(pred))
        real.append(rr)
    return preds, real


def _fold_metrics(preds: list[float], realized: list[float]) -> dict:
    return {
        "n": len([1 for a, b in zip(preds, realized)
                  if a is not None and b is not None]),
        "mse": _mse(preds, realized),
        "bias": _bias(preds, realized),
        "rank_ic": rank_ic(preds, realized),
    }


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------
def run_conditioned_analysis(conn, region: str = "us",
                             signals: list[str] | None = None,
                             train_end: str = "2018-01-01",
                             val_end: str = "2021-01-01",
                             alphas: list[float] | None = None,
                             records: list[dict] | None = None) -> dict:
    """Fit + score Model A (unconditional) vs Model B (ridge-conditioned) on the
    cached features, reporting TEST-fold MSE / bias / RANK-IC per model.

    Protocol
    --------
    * Load features (or use `records` if supplied, for tests), z-score the
      requested signals WITHIN each anchor.
    * Fold split by anchor date:
        TRAIN       anchor <  train_end
        VALIDATION  train_end <= anchor < val_end
        TEST        anchor >= val_end
    * Model A: realized = k*gap, fit on TRAIN+VAL (alpha=0 / OLS), scored on TEST.
    * Model B: realized = k0*gap + Σ kj*(gap*sig_z). The ridge alpha is SELECTED
      on VALIDATION (sweep `alphas`, fit on TRAIN, pick min-VAL-MSE); B is then
      REFIT on TRAIN+VAL at the selected alpha and confirmed ONCE on TEST.
    * Baseline "center_on_spot" = predict 0 (no convergence) scored on TEST.

    `signals` selects which forward signals condition Model B, e.g.
    ["price_mom"], ["earn_surprise_mom"], or both. Records missing a chosen
    signal's z are skipped for Model B only (n reported per model).

    Never raises. Returns a structured dict.
    """
    signals = list(signals if signals is not None else ["price_mom"])
    if alphas is None:
        alphas = [0.0, 0.01, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]

    if records is None:
        records = load_features(conn, region=region)

    result: dict[str, Any] = {
        "region": region, "signals": signals,
        "train_end": train_end, "val_end": val_end,
        "alphas": list(alphas),
        "n_loaded": len(records),
        "ok": True,
    }
    if not records:
        return {**result, "ok": False, "reason": "no_records"}

    std = standardize_within_anchor(records, signals)

    train = [r for r in std if (r.get("anchor") or "") < train_end]
    val = [r for r in std
           if train_end <= (r.get("anchor") or "") < val_end]
    test = [r for r in std if (r.get("anchor") or "") >= val_end]
    trainval = train + val

    result["fold_sizes"] = {"train": len(train), "val": len(val),
                            "test": len(test)}

    # --- Baseline: center on spot (predict 0 return) on TEST ---
    base_preds, base_real = [], []
    for r in test:
        rr = r.get("realized_365d")
        if rr is None:
            continue
        base_preds.append(0.0)
        base_real.append(rr)
    result["baseline_center_on_spot"] = _fold_metrics(base_preds, base_real)

    # --- Model A (unconditional): fit on TRAIN+VAL, score on TEST ---
    Xa, ya = _design_A(trainval)
    if Xa.shape[0] >= 2:
        beta_a = ridge_fit(Xa, ya, alpha=0.0)
    else:
        beta_a = None
    if beta_a is not None:
        pa, ra = _predict_A(test, beta_a)
        result["model_A"] = {
            **_fold_metrics(pa, ra),
            "n_train": int(Xa.shape[0]),
            "coefs": {"gap": float(beta_a[0])},
        }
    else:
        result["model_A"] = {"n": 0, "mse": None, "bias": None,
                             "rank_ic": None, "n_train": int(Xa.shape[0]),
                             "coefs": None, "reason": "insufficient_train"}

    # --- Model B (conditioned, ridge): alpha SELECTED on VAL, confirmed on TEST ---
    Xb_tr, yb_tr, _used_tr = _design_B(train, signals)
    result["model_B"] = _fit_model_b(train, val, test, trainval, signals, alphas)

    # headline: does B beat A on BOTH test MSE and test RANK-IC?
    a = result.get("model_A") or {}
    b = result.get("model_B") or {}
    result["headline"] = _headline(a, b)
    return result


def _fit_model_b(train: list[dict], val: list[dict], test: list[dict],
                 trainval: list[dict], signals: list[str],
                 alphas: list[float]) -> dict:
    """Fit Model B: sweep alpha on TRAIN, SELECT min-VAL-MSE, REFIT on TRAIN+VAL
    at the selected alpha, confirm ONCE on TEST. Returns metrics + selection
    trace. If TRAIN or VAL is too thin, degrade gracefully (fit on TRAIN+VAL at
    the smallest alpha, still confirm on TEST)."""
    Xtr, ytr, _ = _design_B(train, signals)
    Xva, yva, _ = _design_B(val, signals)
    Xtv, ytv, _ = _design_B(trainval, signals)

    n_cols = 1 + len(signals)
    if Xtv.shape[0] < n_cols:
        return {"n": 0, "mse": None, "bias": None, "rank_ic": None,
                "n_train": int(Xtr.shape[0]), "n_val": int(Xva.shape[0]),
                "selected_alpha": None, "coefs": None,
                "reason": "insufficient_data"}

    selected_alpha = None
    val_trace: list[dict] = []
    # Need both a train fit and a val set to SELECT alpha honestly.
    if Xtr.shape[0] >= n_cols and Xva.shape[0] >= 1:
        best_mse = None
        for alpha in alphas:
            beta = ridge_fit(Xtr, ytr, alpha=alpha)
            if beta is None:
                continue
            pv, rv = _predict_B(val, signals, beta)
            vmse = _mse(pv, rv)
            val_trace.append({"alpha": float(alpha), "val_mse": vmse,
                              "n_val": len(pv)})
            if vmse is not None and (best_mse is None or vmse < best_mse):
                best_mse = vmse
                selected_alpha = float(alpha)
    if selected_alpha is None:
        # fallback: no clean val selection possible -> pick a mild default
        selected_alpha = 1.0

    # REFIT on TRAIN+VAL at the selected alpha, confirm ONCE on TEST.
    beta_final = ridge_fit(Xtv, ytv, alpha=selected_alpha)
    if beta_final is None:
        return {"n": 0, "mse": None, "bias": None, "rank_ic": None,
                "n_train": int(Xtr.shape[0]), "n_val": int(Xva.shape[0]),
                "selected_alpha": selected_alpha, "coefs": None,
                "reason": "refit_failed", "val_trace": val_trace}

    pb, rb = _predict_B(test, signals, beta_final)
    coefs = {"gap": float(beta_final[0])}
    for j, s in enumerate(signals):
        coefs[f"gap*{s}_z"] = float(beta_final[j + 1])
    return {
        **_fold_metrics(pb, rb),
        "n_train": int(Xtr.shape[0]),
        "n_val": int(Xva.shape[0]),
        "n_trainval": int(Xtv.shape[0]),
        "selected_alpha": selected_alpha,
        "coefs": coefs,
        "val_trace": val_trace,
    }


def _headline(a: dict, b: dict) -> dict:
    """Does conditioned Model B beat unconditional Model A on BOTH test MSE
    (lower) AND test RANK-IC (higher), out-of-sample?"""
    a_mse, b_mse = a.get("mse"), b.get("mse")
    a_ic, b_ic = a.get("rank_ic"), b.get("rank_ic")
    beats_mse = (a_mse is not None and b_mse is not None and b_mse < a_mse)
    beats_ic = (a_ic is not None and b_ic is not None and b_ic > a_ic)
    return {
        "b_beats_a_mse": bool(beats_mse),
        "b_beats_a_rank_ic": bool(beats_ic),
        "b_beats_a_both": bool(beats_mse and beats_ic),
        "delta_mse": (b_mse - a_mse) if (a_mse is not None and b_mse is not None)
                     else None,
        "delta_rank_ic": (b_ic - a_ic) if (a_ic is not None and b_ic is not None)
                         else None,
    }
