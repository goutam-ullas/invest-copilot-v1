"""Phase 7.37 — track_record_engine unit tests.

Pure-function tests for the hit/return/bucket math. The DB-bound
`_fetch_predictions` and `compute_track_record` paths are smoke-tested
in a separate integration scenario; these tests validate the math
contract that the public methodology box on /track-record advertises.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.engines.track_record_engine import (
    NEGATIVE_THRESHOLD,
    NEUTRAL_BAND_HIGH,
    NEUTRAL_BAND_LOW,
    POSITIVE_THRESHOLD,
    _Pred,
    _bucket_summary,
    _is_hit,
)


def _pred(view: str, entry: float, actual: float, sp_entry: float = 100.0,
          sp_actual: float = 109.0, target: float | None = None,
          conviction: int | None = 70, sector: str = "Technology") -> _Pred:
    return _Pred(
        symbol="TEST",
        sector=sector,
        run_ts=datetime(2025, 1, 1, tzinfo=timezone.utc),
        predicted_view=view,
        predicted_target=target,
        conviction=conviction,
        entry_price=entry,
        actual_price=actual,
        sp_entry_price=sp_entry,
        sp_actual_price=sp_actual,
    )


# ── _is_hit math ────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_positive_hit_at_threshold():
    # POSITIVE call returning exactly +5% lands at the boundary → hit.
    p = _pred("POSITIVE", 100.0, 105.0)
    assert _is_hit(p) is True


@pytest.mark.unit
def test_positive_miss_just_below_threshold():
    # +4.9% misses by a hair.
    p = _pred("POSITIVE", 100.0, 104.9)
    assert _is_hit(p) is False


@pytest.mark.unit
def test_negative_hit_at_threshold():
    p = _pred("NEGATIVE", 100.0, 95.0)
    assert _is_hit(p) is True


@pytest.mark.unit
def test_negative_miss_above_threshold():
    p = _pred("NEGATIVE", 100.0, 96.0)
    assert _is_hit(p) is False


@pytest.mark.unit
def test_neutral_hit_inside_band():
    for actual in [92.0, 100.0, 108.0]:  # -8%, 0%, +8% all inside ±10%
        p = _pred("NEUTRAL", 100.0, actual)
        assert _is_hit(p) is True


@pytest.mark.unit
def test_neutral_miss_outside_band():
    for actual in [85.0, 115.0]:  # -15%, +15% — outside the ±10% band
        p = _pred("NEUTRAL", 100.0, actual)
        assert _is_hit(p) is False


@pytest.mark.unit
def test_unknown_view_returns_none():
    p = _pred("MAYBE", 100.0, 110.0)
    assert _is_hit(p) is None


@pytest.mark.unit
def test_missing_actual_returns_none():
    p = _pred("POSITIVE", 100.0, None)  # type: ignore[arg-type]
    assert _is_hit(p) is None


@pytest.mark.unit
def test_zero_or_negative_entry_returns_none():
    p = _pred("POSITIVE", 0.0, 110.0)
    assert _is_hit(p) is None


# ── return + sp_return math ────────────────────────────────────────────────


@pytest.mark.unit
def test_return_pct_basic():
    p = _pred("POSITIVE", 100.0, 142.0)
    assert p.return_pct == pytest.approx(0.42)


@pytest.mark.unit
def test_sp_return_pct_basic():
    p = _pred("POSITIVE", 100.0, 142.0, sp_entry=100.0, sp_actual=109.0)
    assert p.sp_return_pct == pytest.approx(0.09)


@pytest.mark.unit
def test_reached_target_positive():
    p = _pred("POSITIVE", 100.0, 142.0, target=140.0)
    assert p.reached_target is True
    p2 = _pred("POSITIVE", 100.0, 138.0, target=140.0)
    assert p2.reached_target is False


@pytest.mark.unit
def test_reached_target_negative():
    p = _pred("NEGATIVE", 100.0, 78.0, target=80.0)
    assert p.reached_target is True
    p2 = _pred("NEGATIVE", 100.0, 82.0, target=80.0)
    assert p2.reached_target is False


@pytest.mark.unit
def test_reached_target_neutral_returns_none():
    # NEUTRAL doesn't get a magnitude check (range-bound is the prediction).
    p = _pred("NEUTRAL", 100.0, 100.0, target=100.0)
    assert p.reached_target is None


# ── _bucket_summary aggregation ────────────────────────────────────────────


@pytest.mark.unit
def test_bucket_summary_three_hits_one_miss():
    preds = [
        _pred("POSITIVE", 100.0, 110.0),  # +10% hit
        _pred("POSITIVE", 100.0, 120.0),  # +20% hit
        _pred("POSITIVE", 100.0, 106.0),  # +6% hit
        _pred("POSITIVE", 100.0, 102.0),  # +2% miss
    ]
    s = _bucket_summary(preds)
    assert s["count"] == 4
    assert s["evaluated"] == 4
    assert s["hit_rate"] == 0.75
    # Median of [0.02, 0.06, 0.10, 0.20] = (0.06+0.10)/2 = 0.08
    assert s["median_return"] == pytest.approx(0.08, abs=0.001)


@pytest.mark.unit
def test_bucket_summary_handles_unevaluated_rows():
    preds = [
        _pred("POSITIVE", 100.0, 110.0),
        _pred("POSITIVE", 100.0, None),  # type: ignore[arg-type]
        _pred("POSITIVE", 0.0, 110.0),  # bad entry
    ]
    s = _bucket_summary(preds)
    assert s["count"] == 3
    assert s["evaluated"] == 1  # only the first pred is evaluable
    assert s["hit_rate"] == 1.0


@pytest.mark.unit
def test_bucket_summary_empty():
    s = _bucket_summary([])
    assert s["count"] == 0
    assert s["evaluated"] == 0
    assert s["hit_rate"] is None
    assert s["median_return"] is None


@pytest.mark.unit
def test_beat_sp_rate_computed():
    # 2 of 3 POSITIVE calls beat the S&P benchmark (+9%).
    preds = [
        _pred("POSITIVE", 100.0, 120.0, sp_entry=100.0, sp_actual=109.0),  # +20% beats +9%
        _pred("POSITIVE", 100.0, 115.0, sp_entry=100.0, sp_actual=109.0),  # +15% beats +9%
        _pred("POSITIVE", 100.0, 105.0, sp_entry=100.0, sp_actual=109.0),  # +5% loses
    ]
    s = _bucket_summary(preds)
    assert s["beat_sp_rate"] == pytest.approx(2 / 3, abs=0.001)


# ── threshold sanity ────────────────────────────────────────────────────────


@pytest.mark.unit
def test_thresholds_match_documented_methodology():
    # The /track-record page methodology box renders these constants
    # verbatim; if they drift, the page lies. Lock them with explicit
    # values that the methodology copy also references.
    assert POSITIVE_THRESHOLD == 0.05
    assert NEGATIVE_THRESHOLD == -0.05
    assert NEUTRAL_BAND_LOW == -0.10
    assert NEUTRAL_BAND_HIGH == 0.10
