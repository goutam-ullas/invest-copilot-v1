# app/evals/quant_base.py
"""L2 — deterministic BASE forecaster (zero LLM).

Combine the L1 z-scored feature streams into ONE per-name expected-return signal
per (anchor, horizon). This is the honest, falsifiable floor the whole design is
measured against — a real (if simple) quant factor model.

Design choices that keep it honest (no Goodhart):
  * Weights are FIXED and hand-set by economic bucket — they are NOT fitted on the
    evaluation data. The composite is a bucket-weighted mean of the available
    within-bucket feature z-scores, so a name with a missing feature is not
    penalized (it just averages over what it has).
  * Buckets: momentum (the honest baseline we must beat) gets the largest weight;
    quality / growth / value add the orthogonal fundamental tilt. If the composite
    cannot beat momentum alone, the fundamental streams are weak — that is the
    kill-gate the architecture doc calls for.
  * The composite z IS the ranking signal (`implied_return`); it does not need to
    be a calibrated price for the ranking / portfolio metrics.

Output: rank_rows [{symbol, anchor, horizon, sector, implied_return, realized_return}]
ready for `forecast_significance` and `portfolio_metrics`.
"""
from __future__ import annotations

import logging
from typing import Any

from . import quant_signals as qs

log = logging.getLogger(__name__)

# Economic buckets → the L1 features that populate them. Fixed, defensible.
BUCKETS: dict[str, tuple[str, ...]] = {
    "momentum": ("mom_12_1", "trend_6m", "trend_3m", "low_vol"),
    "quality": ("operating_margin_latest", "operating_margin_trend",
                "ebitda_margin_latest", "buyback"),
    "growth": ("revenue_growth_1y", "revenue_cagr"),
    "value": ("earnings_yield",),
}

# Fixed bucket weights (sum to 1). Momentum-anchored; fundamentals add the tilt.
BUCKET_WEIGHTS: dict[str, float] = {
    "momentum": 0.40,
    "quality": 0.25,
    "growth": 0.20,
    "value": 0.15,
}


def composite_score(feat_z: dict[str, float]) -> float | None:
    """Bucket-weighted mean of available feature z-scores → one composite z.

    Each bucket contributes the (equal-weight) mean of its present features; the
    buckets are combined with BUCKET_WEIGHTS, renormalized over the buckets that
    actually have data (so a name missing a whole bucket is not dragged to 0).
    """
    bucket_vals: dict[str, float] = {}
    for bucket, feats in BUCKETS.items():
        zs = [feat_z[f] for f in feats if f in feat_z and feat_z[f] is not None]
        if zs:
            bucket_vals[bucket] = sum(zs) / len(zs)
    if not bucket_vals:
        return None
    wsum = sum(BUCKET_WEIGHTS[b] for b in bucket_vals)
    if wsum <= 0:
        return None
    return sum(BUCKET_WEIGHTS[b] * v for b, v in bucket_vals.items()) / wsum


def composite_rows(matrix: dict[tuple[str, str], dict[str, float]],
                   context: dict[tuple[str, str], dict[str, Any]],
                   *, horizons: list[int]) -> list[dict[str, Any]]:
    """rank_rows for the L2 composite over the feature matrix + realized context."""
    rows: list[dict[str, Any]] = []
    for (sym, anc), feat_z in matrix.items():
        score = composite_score(feat_z)
        if score is None:
            continue
        meta = context.get((sym, anc))
        if not meta:
            continue
        for h in horizons:
            rr = meta.get(f"realized_{int(h)}d")
            if rr is None:
                continue
            rows.append({
                "symbol": sym, "anchor": anc, "horizon": int(h),
                "sector": meta.get("sector") or "UNKNOWN",
                "implied_return": float(score), "realized_return": float(rr),
                "crps": None,
            })
    return rows


def build_composite_rows(conn, *, symbols: list[str], anchors: list[str],
                         horizons: list[int], region: str,
                         context: dict[tuple[str, str], dict[str, Any]],
                         sector_neutral: bool = False) -> list[dict[str, Any]]:
    """Convenience: L1 feature matrix → L2 composite rank_rows in one call."""
    matrix = qs.feature_matrix(conn, symbols=symbols, anchors=anchors, region=region,
                               context=context, sector_neutral=sector_neutral)
    return composite_rows(matrix, context, horizons=horizons)
