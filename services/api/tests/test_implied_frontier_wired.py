"""The price does not identify a single implied growth rate.

`implied_frontier` was written on 2026-08-01 and never wired to anything,
pending a commit-or-delete decision with a rule declared in advance: commit if
coverage >= 70% and the median CAGR range exceeds 5pp.

Measured 2026-08-28 across ru:v2 on the production kernel — 77 of 122 names
produce a frontier (63.1%), median span 17.1pp, 97% above 5pp, none below 2pp.
Coverage missed; materiality passed by more than three times. Committed by
hand on the reasoning that the shortfall is the same population that cannot be
inverted at all (banks, REITs, insurers, thin history), which has no point
solution to publish either — while UPS publishing "4.3% implied growth" out of
a -7.1%..28.2% range is a misrepresentation rather than a simplification.
"""
from __future__ import annotations

import pytest

from app.engines.quant_briefing import _render_implied_expectations


def _imp(frontier=None):
    out = {
        "ok": True, "invertible": True, "spot": 505.43,
        "implied": {"g0": 0.2752, "implied_5y_cagr": 0.1928,
                    "terminal_margin": 0.4808, "margin_start": 0.5343},
        "growth_durability_pct": 0.92,
        "solve": {"multi_driver": True, "converged": True, "bound_side": None},
        "dual": {"implied_erp": 0.067},
        "interpretation": "Market prices a p92 growth-durability path.",
    }
    if frontier is not None:
        out["frontier"] = frontier
    return out


FRONTIER = {
    "ok": True, "margin_start": 0.5343, "spot": 505.43,
    "cagr_range": [0.1518, 0.1911],
    "at_flat_margin_cagr": 0.1702,
    "point_solution_cagr": 0.1928,
    "interpretation": ("To justify today's price the market needs 17.0% 5y revenue "
                       "CAGR at today's margin, or 15.2% if margin reaches 58.4% "
                       "(+5pp). Growth and margin are substitutes here; the price "
                       "alone does not say which the market expects."),
}


def test_the_block_states_the_trade_off_not_just_the_point():
    out = _render_implied_expectations(_imp(FRONTIER))
    assert "Growth and margin are substitutes" in out
    assert "15.2%-19.1%" in out


def test_the_point_is_labelled_as_a_choice_rather_than_a_reading():
    """The tie-break is decided by which prior happens to be tighter. Printing
    the winner without saying so states an arbitrary choice as a fact."""
    out = _render_implied_expectations(_imp(FRONTIER))
    assert "ONE point on that range" in out
    assert "not because the price identifies it" in out


def test_a_name_with_no_frontier_still_renders_the_point():
    """Coverage is 63%. The block must degrade to what it said before rather
    than disappear for the other 37%."""
    out = _render_implied_expectations(_imp(None))
    assert "IMPLIED EXPECTATIONS" in out
    assert "19.3%" in out
    assert "substitutes" not in out


def test_a_failed_frontier_is_not_half_rendered():
    out = _render_implied_expectations(_imp({"ok": False}))
    assert "ONE point on that range" not in out
    assert "19.3%" in out


def test_the_frontier_is_built_from_the_solved_ctx_and_drivers(monkeypatch):
    """Built from the solve rather than a re-derived kernel, so the frontier
    and the point cannot describe different models. A frontier whose range
    excluded its own point solution would be exactly that failure."""
    from app.engines.expectations import expectations_inversion as xi

    seen: dict = {}

    def _fake(kernel, *, point_cagr=None):
        seen["kernel"] = kernel
        seen["point_cagr"] = point_cagr
        return {"ok": True, "cagr_range": [0.15, 0.19]}

    import app.engines.expectations.implied_frontier as ifr
    monkeypatch.setattr(ifr, "implied_frontier", _fake)
    monkeypatch.setattr(xi, "XE_IMPLIED_FRONTIER_ENABLED", True)

    out = xi._frontier_from_solve("CTX", 505.43, {"g0": 0.27}, 0.5343, 0.1928)
    assert out == {"ok": True, "cagr_range": [0.15, 0.19]}
    assert seen["kernel"]["ctx"] == "CTX"
    assert seen["kernel"]["spot"] == 505.43
    assert seen["kernel"]["market_drivers"] == {"g0": 0.27}
    assert seen["kernel"]["margin_start"] == 0.5343
    assert seen["point_cagr"] == 0.1928, "the point must travel with its own range"


def test_the_frontier_can_be_switched_off_without_touching_the_point(monkeypatch):
    from app.engines.expectations import expectations_inversion as xi
    monkeypatch.setattr(xi, "XE_IMPLIED_FRONTIER_ENABLED", False)
    assert xi._frontier_from_solve("CTX", 505.43, {"g0": 0.27}, 0.5343, 0.1928) is None


def test_a_frontier_failure_never_breaks_the_inversion(monkeypatch):
    """A missing frontier must leave the point solution exactly as it was."""
    from app.engines.expectations import expectations_inversion as xi
    import app.engines.expectations.implied_frontier as ifr

    def _boom(kernel, *, point_cagr=None):
        raise RuntimeError("grid failed")

    monkeypatch.setattr(ifr, "implied_frontier", _boom)
    monkeypatch.setattr(xi, "XE_IMPLIED_FRONTIER_ENABLED", True)
    assert xi._frontier_from_solve("CTX", 505.43, {"g0": 0.27}, 0.5343, 0.1928) is None


def test_the_published_range_always_contains_its_own_point():
    """The one incoherence this module exists to prevent.

    The grid runs a fixed offset band around today's margin, but the point
    solution is free to land outside it: AAPL solves to a terminal margin of
    29.5% against a 34.8% start — below the -5pp floor — so its 15.2% CAGR sat
    just above the frontier's 14.9% maximum. A point presented as lying on a
    range it is not on is worse than publishing the point alone.
    """
    from app.engines.expectations.implied_frontier import implied_frontier

    class _Ctx:
        pass

    calls = {}

    def _solve(ctx, spot, base, m):
        # Faithful to the real discrepancy: even at the point's own margin the
        # grid's solve lands a fraction BELOW the point solution (AAPL: 15.07%
        # against 15.22%). If the grid agreed exactly there would be nothing to
        # guard. Everything else on the grid is lower still.
        calls.setdefault("margins", []).append(round(m, 6))
        if abs(m - 0.2954) < 1e-6:
            return 0.1507
        return 0.1214 - (m - 0.3478) * 0.5

    import app.engines.expectations.implied_frontier as ifr
    orig = ifr._solve_cagr_for_margin
    ifr._solve_cagr_for_margin = _solve
    try:
        out = implied_frontier(
            {"ctx": _Ctx(), "spot": 100.0, "margin_start": 0.3478,
             "market_drivers": {"g0": 0.2, "mstar": 0.2954}},
            point_cagr=0.1522)
    finally:
        ifr._solve_cagr_for_margin = orig

    assert out and out["ok"]
    lo, hi = out["cagr_range"]
    assert lo <= 0.1522 <= hi, "the range excluded the point it carries"
    # the solved margin is on the grid, not merely absorbed into the range
    assert any(abs(m - 0.2954) < 1e-6 for m in calls["margins"]), \
        "the point's own margin was never solved"
