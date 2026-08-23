"""Forward-only band scoring: every row records its band, and aggregates refuse to mix."""
from __future__ import annotations

import pytest

from app.engines.analyst_calibration import (
    BAND_FIXED_V0, _HOLD_HIT_BAND, _is_hit, assert_single_band,
)


def test_legacy_callers_are_byte_identical():
    """band=None must keep the historical constant, so nothing already scored moves."""
    assert _is_hit("NEUTRAL", 0.04) is True          # inside +/-5%
    assert _is_hit("NEUTRAL", 0.06) is False
    assert _HOLD_HIT_BAND == 0.05


def test_a_supplied_band_is_used():
    assert _is_hit("NEUTRAL", 0.08, band=0.14) is True    # inside a vol-scaled band
    assert _is_hit("NEUTRAL", 0.08, band=0.05) is False   # outside the legacy one


def test_directional_views_ignore_the_band():
    """The band governs NEUTRAL only; a POSITIVE call is right if the move is up."""
    for b in (None, 0.05, 0.40):
        assert _is_hit("POSITIVE", 0.01, band=b) is True
        assert _is_hit("NEGATIVE", 0.01, band=b) is False


def test_aggregating_one_band_is_fine():
    assert assert_single_band(["fixed:v0"] * 5) == "fixed:v0"
    assert assert_single_band([None, None]) == BAND_FIXED_V0


def test_aggregating_ACROSS_bands_RAISES():
    """SABOTAGE. The mixed number looks entirely reasonable, which is why this is a
    hard failure rather than a warning."""
    with pytest.raises(ValueError, match="refusing to aggregate"):
        assert_single_band(["fixed:v0", "neutral-band:v1"])


def test_the_guard_names_the_bands_it_refused():
    with pytest.raises(ValueError) as e:
        assert_single_band(["fixed:v0", "neutral-band:v1", "fixed:v0"])
    assert "fixed:v0" in str(e.value) and "neutral-band:v1" in str(e.value)


def test_why_mixing_matters_demonstrated_numerically():
    """The two bands score the same population very differently, which is the
    whole reason the guard exists."""
    moves = [0.02, 0.04, 0.06, 0.09, 0.13, 0.20]
    legacy = sum(1 for m in moves if _is_hit("NEUTRAL", m))
    scaled = sum(1 for m in moves if _is_hit("NEUTRAL", m, band=0.14))
    assert legacy == 2 and scaled == 5      # 33% vs 83% on identical outcomes
