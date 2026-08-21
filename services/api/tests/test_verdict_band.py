"""Tests for the volatility-scaled NEUTRAL band."""
from __future__ import annotations

import math

import pytest

from app.engines.verdict_band import (
    BAND_ID, NEUTRAL_BAND_K, describe, horizon_sigma, is_neutral_hit, neutral_band,
)

ANN = 252 ** 0.5
def daily(annual_vol): return annual_vol / ANN


def test_unknown_volatility_returns_none_not_a_default():
    """A band that cannot be computed must be ABSENT. Silently defaulting would
    score an unknown-vol name against a number nobody chose."""
    assert neutral_band(None, 63) is None
    assert neutral_band(0.0, 63) is None
    assert neutral_band(-0.1, 63) is None
    assert horizon_sigma(None, 63) is None


def test_unscoreable_prediction_is_none_not_a_miss():
    assert is_neutral_hit(0.02, None, 63) is None


def test_band_scales_with_sqrt_of_horizon():
    dv = daily(0.35)
    b3, b12 = neutral_band(dv, 63), neutral_band(dv, 252)
    assert b12 / b3 == pytest.approx(2.0, rel=0.02)      # sqrt(252/63) = 2


def test_band_scales_with_the_NAME_which_is_the_whole_point():
    """The measured defect: per-name mean |excess 3m move| runs p10 2.4% to p90
    34.8%, a 14.4x spread, against ONE fixed 5% band. Two names 6x apart in vol
    must get bands 6x apart."""
    calm, wild = neutral_band(daily(0.12), 63), neutral_band(daily(0.72), 63)
    assert wild / calm == pytest.approx(6.0, rel=0.05)
    assert calm < 0.05 < wild                            # the old fixed band sat between them


def test_floor_and_cap_bound_a_degenerate_sigma():
    assert neutral_band(daily(0.0001), 63) == 0.02
    assert neutral_band(daily(50.0), 63) == 0.60


def test_smaller_k_demands_a_stronger_claim():
    dv = daily(0.35)
    assert neutral_band(dv, 63, k=0.4) < neutral_band(dv, 63, k=0.8)


def test_default_k_puts_the_band_at_the_names_median_absolute_move():
    """k=0.8 is chosen so the band sits at E|X| = sigma*sqrt(2/pi) = 0.798*sigma,
    i.e. a NEUTRAL that is right half the time by chance. Declared, not tuned."""
    assert NEUTRAL_BAND_K == pytest.approx(math.sqrt(2 / math.pi), abs=0.01)


def test_hit_predicate_uses_the_scaled_band():
    dv = daily(0.35)                                     # 3m band ~14%
    assert is_neutral_hit(0.08, dv, 63) is True          # would MISS the old 5% band
    assert is_neutral_hit(0.20, dv, 63) is False


def test_describe_carries_the_band_id_and_the_comparability_warning():
    """A scored row without a band id cannot be compared to anything, and widening
    a band raises the NEUTRAL hit rate mechanically -- that must travel with the
    number, not live in a commit message."""
    d = describe()
    assert d["band_id"] == BAND_ID
    assert "NOT" in d["comparability_warning"]
    assert d["k_sigma"] == NEUTRAL_BAND_K
