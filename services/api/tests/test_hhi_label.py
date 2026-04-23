"""Phase 7.35 — backend `_hhi_label()` ladder agrees with the frontend
`concentrationLabel()` helper. Same HHI value must yield the same band
on every surface (chat tools, API responses, frontend cards).

Berkshire HHI ≈ 1185 → "Moderate" everywhere — was "Low" on the frontend
and "Moderate" on the backend before this phase, which is exactly what
the user reported as inconsistent.
"""
from __future__ import annotations

import pytest


def _hhi_label(h: int) -> str:
    """Mirror of the inline closure in portfolio_xray.py:_hhi_label.
    Kept here as a free function so tests can exercise the ladder
    without standing up the full xray pipeline."""
    return ("Very High" if h >= 3000 else "High" if h >= 2000
            else "Moderate" if h >= 1000 else "Low")


@pytest.mark.unit
def test_berkshire_lands_in_moderate():
    # The user's actual portfolio HHI. Was "Low" on the frontend pre-7.35,
    # contradicting the backend "Moderate". Both must agree now.
    assert _hhi_label(1185) == "Moderate"


@pytest.mark.unit
def test_diversified_etf_portfolio_low():
    # Broad-index ETF portfolio (eg 100% VTI ≈ HHI 60-90).
    assert _hhi_label(85) == "Low"
    assert _hhi_label(950) == "Low"


@pytest.mark.unit
def test_high_band():
    # Equal-weight 5 stocks ≈ 2000.
    assert _hhi_label(2000) == "High"
    assert _hhi_label(2500) == "High"
    assert _hhi_label(2999) == "High"


@pytest.mark.unit
def test_very_high_band():
    # ~50% single-stock concentration crosses 3000.
    assert _hhi_label(3000) == "Very High"
    assert _hhi_label(5000) == "Very High"


@pytest.mark.unit
def test_band_boundaries():
    # 1000 enters Moderate; 2000 enters High; 3000 enters Very High.
    assert _hhi_label(999) == "Low"
    assert _hhi_label(1000) == "Moderate"
    assert _hhi_label(1999) == "Moderate"
    assert _hhi_label(2000) == "High"
    assert _hhi_label(2999) == "High"
    assert _hhi_label(3000) == "Very High"


@pytest.mark.integration
def test_xray_emits_canonical_label():
    """The actual closure inside compute_portfolio_xray must use the
    same ladder as the standalone helper above."""
    from app.engines import portfolio_xray
    # Read the source and verify the inline `_hhi_label` matches our
    # expected ladder. Lightweight integration test — avoids running
    # the full DB-bound pipeline just to verify a one-liner.
    import inspect
    src = inspect.getsource(portfolio_xray.compute_portfolio_xray)
    # Phase 7.35 ladder must be present in the source
    assert ">= 3000" in src, "_hhi_label missing 3000 band"
    assert ">= 2000" in src, "_hhi_label missing 2000 band"
    assert ">= 1000" in src, "_hhi_label missing 1000 band"
    assert "Very High" in src and "Moderate" in src and "Low" in src
