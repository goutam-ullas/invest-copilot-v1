"""
track_record.py — Phase 7.37 public hit-rate endpoint.

Exposes a single GET endpoint `/track-record/summary?horizon=12mo` that
returns the aggregation produced by `track_record_engine.compute_track_record`.

Public — no auth. The page at /track-record is a marketing surface
designed to be linkable from FAQs, the accuracy page, the FramingNote
("see our track record"), and external posts.

Cached server-side per (horizon, region) for 24h. Recomputing the
aggregation is cheap (~200ms on a few thousand predictions) but the
page may get a lot of hits and the underlying data only changes once
per week (when the calibration cron runs).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, Query

from ..engines.track_record_engine import compute_track_record, compute_symbol_track_record

log = logging.getLogger(__name__)

router = APIRouter(prefix="/track-record", tags=["track-record"])

# In-process cache. Restart on every Fly deploy = automatic invalidation.
_CACHE_TTL_SECONDS = 24 * 3600
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _cache_get(key: str) -> dict[str, Any] | None:
    entry = _cache.get(key)
    if not entry:
        return None
    ts, payload = entry
    if time.time() - ts > _CACHE_TTL_SECONDS:
        _cache.pop(key, None)
        return None
    return payload


def _cache_set(key: str, value: dict[str, Any]) -> None:
    _cache[key] = (time.time(), value)


@router.get("/summary")
def get_summary(
    horizon: str = Query("12mo", regex="^(3mo|6mo|12mo)$"),
    region: str = Query("us"),
):
    """Return aggregated hit-rate / median-return / beat-S&P metrics
    bucketed by directional view, conviction band, and sector."""
    key = f"{horizon}:{region}"
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        result = compute_track_record(horizon=horizon, region=region)
        _cache_set(key, result)
        return result
    except Exception as e:
        log.exception("track_record summary failed: %s", e)
        # Return an empty-but-valid shape rather than 500ing — the
        # page should render with "no data yet" gracefully.
        return {
            "horizon": horizon,
            "predictions_total": 0,
            "predictions_evaluated": 0,
            "overall": {"count": 0, "evaluated": 0, "hit_rate": None,
                        "median_return": None, "median_sp_return": None,
                        "beat_sp_rate": None, "reached_target_rate": None},
            "by_view": {}, "by_conviction": {}, "by_sector": {},
            "best_calls": [], "worst_calls": [],
            "error": "aggregation_failed",
        }


# NOTE: must be declared BEFORE `/{symbol}` — that path param would otherwise
# swallow this literal segment.
@router.get("/forward-ledger")
def get_forward_ledger_record(horizon: int = Query(365, ge=30, le=1095)):
    """The forward ledger as a public, auditable record (E1).

    Public, like the rest of this router. Predictions are sealed at their anchor
    date — before the outcome exists — and each anchor carries a SHA-256
    commitment digest so the record can be re-derived and checked later. Anchors
    that have not matured report `sealed` and claim NO performance."""
    key = f"fwdledger:{horizon}"
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        from ..evals.forward_ledger import public_record
        result = public_record(horizon=horizon)
        _cache_set(key, result)
        return result
    except Exception as e:
        log.exception("forward ledger record failed: %s", e)
        return {"ok": False, "horizon_days": horizon, "arms": [], "error": "record_unavailable"}


@router.get("/{symbol}")
def get_symbol_track_record(
    symbol: str,
    horizon: str = Query("12mo", regex="^(3mo|6mo|12mo)$"),
    region: str = Query("us"),
):
    """Per-symbol track record for the verdict trust line (M2.3).

    Public (like /summary). Returns {evaluated_count, hits, hit_rate, ...} or a
    `building` shape when there are no evaluated calls yet — never 500s, so the
    trust line renders an honest empty state instead of erroring."""
    sym = (symbol or "").strip().upper()
    key = f"sym:{sym}:{horizon}:{region}"
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        result = compute_symbol_track_record(sym, horizon=horizon, region=region)
        if result is None:
            result = {"symbol": sym, "horizon": horizon, "evaluated_count": 0,
                      "hit_rate": None, "freshness_label": "building"}
        _cache_set(key, result)
        return result
    except Exception as e:
        log.exception("track_record symbol %s failed: %s", sym, e)
        return {"symbol": sym, "horizon": horizon, "evaluated_count": 0,
                "hit_rate": None, "freshness_label": "building", "error": "lookup_failed"}
