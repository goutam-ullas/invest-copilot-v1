"""Turning "the price needs 17% group growth" into what each segment must do.

Almost nobody can hold a view on a group revenue CAGR. Plenty of people can
hold one on whether Azure keeps compounding near 30%. The decomposition is what
makes the headline question answerable rather than rhetorical.

The allocation rule has to be assumption-free or it re-introduces the arbitrary
weighting the blend was retired for: hold every OTHER segment at its own
trailing history and solve for the one in question, asking each the same
question in turn.
"""
from __future__ import annotations

import pytest

from app.engines.expectations.implied_decomposition import (
    decompose_implied_growth, _cagr,
)


class _Conn:
    """Segment history, in the shape company_segments returns."""

    def __init__(self, rows):
        self._rows = rows

    def execute(self, *_a, **_k):
        return self

    def fetchall(self):
        return self._rows

    def close(self):
        pass


def _patch(monkeypatch, segs, total, history):
    import app.engines.segment_engine as se
    import app.engines.forward_model as fm
    monkeypatch.setattr(se, "get_segment_historicals", lambda s, *a, **k: segs)
    monkeypatch.setattr(fm, "_extract_historical", lambda s, c: {"latest_revenue": total})
    return _Conn(history)


TWO_SEGS = [
    {"name": "Big", "current_revenue": 800.0},
    {"name": "Small", "current_revenue": 200.0},
]
# Big compounds 5%/yr over 5y, Small 10%/yr.
HISTORY = (
    [("Big", y, 800.0 / (1.05 ** (2025 - y))) for y in range(2020, 2026)]
    + [("Small", y, 200.0 / (1.10 ** (2025 - y))) for y in range(2020, 2026)]
)


def test_each_segment_is_asked_what_it_must_do_if_the_rest_behaves(monkeypatch):
    conn = _patch(monkeypatch, TWO_SEGS, 1000.0, HISTORY)
    out = decompose_implied_growth("TEST", 0.08, conn=conn, years=5)
    assert out["ok"] is True
    big = next(s for s in out["segments"] if s["name"] == "Big")
    small = next(s for s in out["segments"] if s["name"] == "Small")

    # Group must reach 1000 * 1.08^5. Small at its own 10% contributes
    # 200*1.10^5; Big must cover the residual.
    target = 1000 * 1.08 ** 5
    residual = target - 200 * 1.10 ** 5
    assert big["required_cagr"] == pytest.approx((residual / 800) ** 0.2 - 1, abs=1e-3)
    assert big["own_trailing_cagr"] == pytest.approx(0.05, abs=1e-3)
    assert small["own_trailing_cagr"] == pytest.approx(0.10, abs=1e-3)


def test_the_stretch_against_its_own_history_is_stated(monkeypatch):
    conn = _patch(monkeypatch, TWO_SEGS, 1000.0, HISTORY)
    out = decompose_implied_growth("TEST", 0.08, conn=conn, years=5)
    big = next(s for s in out["segments"] if s["name"] == "Big")
    assert big["gap_vs_own_history_pp"] == pytest.approx(
        (big["required_cagr"] - big["own_trailing_cagr"]) * 100, abs=0.05)
    assert big["gap_vs_own_history_pp"] > 0, "8% group needs more than Big's 5%"


def test_unreconciled_segments_are_refused_not_decomposed(monkeypatch):
    """`company_segments` mixes taxonomies — MSFT's rows sum to 2.00x company
    revenue, LI's to 6.99x — and `fraction_of_revenue` normalises to 1.000
    regardless, hiding it. Allocating a real requirement across weights that
    are not a partition would be worse than saying nothing."""
    conn = _patch(monkeypatch, TWO_SEGS, 500.0, HISTORY)   # segs sum to 2.0x
    out = decompose_implied_growth("TEST", 0.08, conn=conn, years=5)
    assert out["ok"] is False
    assert out["reason"] == "segments_do_not_reconcile"
    assert out["ratio"] == pytest.approx(2.0, abs=0.01)
    assert "do not" in out["note"] or "overlap" in out["note"]


def test_an_incomplete_segment_set_is_refused_too(monkeypatch):
    """KO reports 0.78x — four of six segments missing."""
    conn = _patch(monkeypatch, TWO_SEGS, 1400.0, HISTORY)   # segs sum to 0.71x
    out = decompose_implied_growth("TEST", 0.08, conn=conn, years=5)
    assert out["ok"] is False and out["reason"] == "segments_do_not_reconcile"


def test_a_negative_requirement_is_still_a_requirement(monkeypatch):
    """At 1% group growth Big alone nearly covers it, so Small may shrink and
    the group still clears the bar. That is a real answer, not a null."""
    conn = _patch(monkeypatch, TWO_SEGS, 1000.0, HISTORY)
    out = decompose_implied_growth("TEST", 0.01, conn=conn, years=5)
    small = next(s for s in out["segments"] if s["name"] == "Small")
    assert small["required_cagr"] is not None and small["required_cagr"] < 0


def test_a_segment_that_is_not_the_constraint_says_so(monkeypatch):
    """When the rest of the business already exceeds the implied total on its
    own history, the segment has no requirement at all — information, not a
    null. Big at its 5% overshoots a -2% group target by itself."""
    conn = _patch(monkeypatch, TWO_SEGS, 1000.0, HISTORY)
    out = decompose_implied_growth("TEST", -0.02, conn=conn, years=5)
    small = next(s for s in out["segments"] if s["name"] == "Small")
    assert small["required_cagr"] is None
    assert "not the constraint" in small["note"]


def test_a_single_segment_is_not_a_decomposition(monkeypatch):
    conn = _patch(monkeypatch, [TWO_SEGS[0]], 800.0, HISTORY)
    out = decompose_implied_growth("TEST", 0.08, conn=conn, years=5)
    assert out["ok"] is False and out["reason"] == "too_few_segments"


def test_no_implied_growth_means_nothing_to_decompose():
    assert decompose_implied_growth("TEST", None)["reason"] == "no_implied_growth"


def test_it_never_raises(monkeypatch):
    import app.engines.segment_engine as se
    monkeypatch.setattr(se, "get_segment_historicals",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out = decompose_implied_growth("TEST", 0.08, conn=_Conn([]))
    assert out["ok"] is False


def test_cagr_handles_a_collapsed_segment():
    assert _cagr(100.0, 0.0, 5) == pytest.approx(-0.99)
    assert _cagr(0.0, 100.0, 5) is None
