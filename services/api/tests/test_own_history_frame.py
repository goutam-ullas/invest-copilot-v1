"""The company's own record as a second reference frame.

The cohort percentile answers "how unusual among comparable firms" and cannot
answer "how unusual for this company". Measured on the See-it-live eight the two
frames disagree sharply — NVDA needs 0.32x its own five-year pace at cohort p92,
AAPL needs 4.47x at p91 — so a page carrying only the percentile would call
those two the same stock.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import feasibility as F


def _hist(monkeypatch, **kw):
    base = {"rev_cagr_5y": 0.683, "years_available": 5,
            "ebitda_margin_latest": 0.617, "ebitda_margin_avg": 0.541,
            "ebitda_margin_trend": "up", "rev_std_dev": 0.495}
    base.update(kw)
    monkeypatch.setattr("app.engines.forward_model._extract_historical",
                        lambda s, c=None: base)


def test_nvda_shape_reads_undemanding_against_its_own_record(monkeypatch):
    _hist(monkeypatch)
    out = F.own_history("NVDA", None, 0.221, 0.5624)
    assert out["required_vs_own_ratio"] == pytest.approx(0.323, abs=0.01)
    assert out["reading"] == "undemanding"
    assert out["margin_direction"] == "easing"   # needs 56.2% against 61.7% today


def test_aapl_shape_reads_far_above_its_own_record(monkeypatch):
    _hist(monkeypatch, rev_cagr_5y=0.033, ebitda_margin_latest=0.348,
          ebitda_margin_avg=0.340, rev_std_dev=0.041)
    out = F.own_history("AAPL", None, 0.146, 0.294)
    assert out["required_vs_own_ratio"] == pytest.approx(4.42, abs=0.05)
    assert out["reading"] == "far above its own record"


def test_the_two_frames_can_disagree(monkeypatch):
    """The whole point: identical cohort percentiles, opposite own-record
    readings. If this ever stops being possible the frame is redundant."""
    _hist(monkeypatch)
    nvda = F.own_history("NVDA", None, 0.221, 0.56)
    _hist(monkeypatch, rev_cagr_5y=0.033)
    aapl = F.own_history("AAPL", None, 0.146, 0.29)
    assert nvda["reading"] != aapl["reading"]
    assert nvda["required_vs_own_ratio"] < 1.0 < aapl["required_vs_own_ratio"]


def test_a_shrinking_company_gets_no_ratio(monkeypatch):
    """A ratio against a negative or near-zero base is arithmetic, not a
    comparison, and would read as a wild multiple."""
    _hist(monkeypatch, rev_cagr_5y=-0.04)
    assert F.own_history("X", None, 0.10, 0.2)["required_vs_own_ratio"] is None
    _hist(monkeypatch, rev_cagr_5y=0.002)
    assert F.own_history("Y", None, 0.10, 0.2)["required_vs_own_ratio"] is None


def test_thin_history_returns_absent_not_a_guess(monkeypatch):
    _hist(monkeypatch, years_available=2)
    assert F.own_history("NEW", None, 0.10, 0.2) is None
    _hist(monkeypatch, rev_cagr_5y=None)
    assert F.own_history("NEW", None, 0.10, 0.2) is None


def test_margin_direction_names_expansion_too(monkeypatch):
    _hist(monkeypatch, ebitda_margin_latest=0.373)
    out = F.own_history("GOOGL", None, 0.135, 0.426)   # needs 42.6% vs 37.3%
    assert out["margin_direction"] == "expansion"
