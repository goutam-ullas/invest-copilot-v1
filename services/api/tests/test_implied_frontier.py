"""Tests for `app/engines/expectations/implied_frontier.py`.

The module reports the SET of (growth, margin) pairs consistent with spot instead
of the one arbitrary tie-break the point solve publishes. These tests pin the two
properties that make that claim true rather than decorative:

1. **Every returned point actually reprices to spot.** A frontier whose points do
   not hit the price is a picture, not a measurement. Checked directly against
   `implied_price` rather than against the module's own bisection.
2. **The trade-off has the right SIGN and is MONOTONE** — a higher terminal margin
   must require less growth. If that failed, the "growth and margin are
   substitutes" sentence the module publishes would be false.

Plus the failure modes the docstring says it must not have: no clamped endpoint
returned as a solve, no partially-filled frontier presented as complete.

No DB, no network, no LLM. The context is synthetic so the arithmetic is the only
thing under test.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import expectations_inversion as xe
from app.engines.expectations.implied_frontier import (
    implied_frontier,
    _solve_cagr_for_margin,
)


def _ctx(**over):
    """A well-behaved mid-cap: positive FCF, no leverage pathology, legacy
    (non-fix-C) reinvestment so the test does not depend on the flag."""
    base = dict(
        rev0=10_000.0,
        margin_start=0.25,
        capex=0.05,
        nwc=0.02,
        tax=0.21,
        net_debt=1_000.0,
        shares=1_000.0,
        wacc=0.09,
        g_term=0.025,
        midyear=False,
    )
    base.update(over)
    return xe._Ctx(**base)


def _drivers(**over):
    d = {"g0": 0.08, "lam": 0.25, "mstar": 0.25, "T": 4.0}
    d.update(over)
    return d


def _kernel(ctx, drivers, spot):
    return {"ctx": ctx, "spot": spot, "market_drivers": drivers,
            "margin_start": ctx.margin_start}


def _spot_for(ctx, drivers):
    """A price the kernel can actually produce, so the frontier is solvable by
    construction rather than by luck."""
    return xe.implied_price(drivers, ctx)


# ---------------------------------------------------------------------------
# 1. The frontier's points reprice to spot
# ---------------------------------------------------------------------------

def test_every_frontier_point_reprices_to_spot():
    ctx, drivers = _ctx(), _drivers()
    spot = _spot_for(ctx, drivers)
    out = implied_frontier(_kernel(ctx, drivers, spot))
    assert out and out["ok"] and out["points"]

    for p in out["points"]:
        # Re-derive g0 from the published CAGR the same way the module does, then
        # price it. Agreement within 0.5% of spot is the claim being made.
        g0 = _g0_for_cagr(ctx, drivers, p["terminal_margin"], p["implied_5y_cagr"])
        d = dict(drivers, mstar=p["terminal_margin"], g0=g0)
        price = xe.implied_price(d, ctx)
        assert abs(price / spot - 1.0) < 0.005, (p, price, spot)


def _g0_for_cagr(ctx, drivers, mstar, target_cagr):
    lo, hi = xe._BOUNDS["g0"]
    d = dict(drivers, mstar=mstar)

    def cagr_at(g0):
        return xe._implied_5y_cagr(dict(d, g0=g0), ctx)

    for _ in range(60):
        mid = (lo + hi) / 2.0
        if cagr_at(mid) < target_cagr:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


# ---------------------------------------------------------------------------
# 2. The substitution has the right sign and is monotone
# ---------------------------------------------------------------------------

def test_higher_terminal_margin_requires_less_growth():
    ctx, drivers = _ctx(), _drivers()
    spot = _spot_for(ctx, drivers)
    out = implied_frontier(_kernel(ctx, drivers, spot))
    assert out and len(out["points"]) >= 3

    ordered = sorted(out["points"], key=lambda p: p["terminal_margin"])
    cagrs = [p["implied_5y_cagr"] for p in ordered]
    assert cagrs == sorted(cagrs, reverse=True), ordered
    # …and the span is material, not a rounding artefact. If growth and margin
    # were not real substitutes the range would collapse and the module's
    # headline sentence would be empty.
    assert (max(cagrs) - min(cagrs)) > 0.01, cagrs
    assert out["cagr_range"] == [min(cagrs), max(cagrs)]


def test_flat_margin_point_matches_the_point_solve():
    """The 0pp offset must reproduce the solve's own answer, or the frontier
    cannot be read as a widening of the published number."""
    ctx, drivers = _ctx(), _drivers()
    spot = _spot_for(ctx, drivers)
    out = implied_frontier(_kernel(ctx, drivers, spot))
    assert out
    point_cagr = xe._implied_5y_cagr(drivers, ctx)
    # drivers["mstar"] equals margin_start here, so the flat-margin frontier point
    # is solving the same problem the point solve already answered.
    assert out["at_flat_margin_cagr"] == pytest.approx(point_cagr, abs=0.005)


# ---------------------------------------------------------------------------
# 3. Failure modes the docstring commits to
# ---------------------------------------------------------------------------

def test_unreachable_spot_returns_none_not_a_clamped_endpoint():
    """A price outside what the kernel can produce at any growth rate must come
    back as None. An endpoint would read as a solved answer."""
    ctx, drivers = _ctx(), _drivers()
    reachable_max = xe.implied_price(dict(drivers, g0=xe._BOUNDS["g0"][1]), ctx)
    assert _solve_cagr_for_margin(ctx, reachable_max * 10.0, drivers, 0.25) is None
    assert _solve_cagr_for_margin(ctx, 1e-6, drivers, 0.25) is None


def test_returns_none_when_nothing_on_the_grid_solves():
    ctx, drivers = _ctx(), _drivers()
    out = implied_frontier(_kernel(ctx, drivers, 1e-6))
    assert out is None


def test_a_degenerate_one_point_grid_is_not_published_as_a_frontier():
    """MEASURED on prod: a 61.7%-margin name (NVDA) has every offset at or above
    0pp clipped by the mstar bound, leaving ONE solved point — which `_describe`
    then rendered as "consistent with 21.1%-21.1% depending on the terminal
    margin". A range of one is a point with extra words, so it must come back as
    None."""
    import app.engines.expectations.implied_frontier as mod

    # NVDA's actual margin. Above `_MSTAR_HI`, so every offset from 0pp up is
    # clipped and only −5pp (0.567) stays in bounds.
    ctx = _ctx(margin_start=0.617)
    drivers = _drivers(mstar=0.617)
    spot = _spot_for(ctx, drivers)
    out = implied_frontier(_kernel(ctx, drivers, spot))
    assert out is None, out

    # …and the guard is what does it, not an unrelated failure: drop the minimum
    # to 1 and the same call returns a one-point "frontier".
    prev = mod._MIN_POINTS
    mod._MIN_POINTS = 1
    try:
        loose = implied_frontier(_kernel(ctx, drivers, spot))
    finally:
        mod._MIN_POINTS = prev
    assert loose is not None and len(loose["points"]) == 1
    assert loose["cagr_range"][0] == loose["cagr_range"][1]


def test_missing_inputs_return_none_and_never_raise():
    ctx, drivers = _ctx(), _drivers()
    spot = _spot_for(ctx, drivers)
    for bad in (
        {"ctx": None, "spot": spot, "market_drivers": drivers, "margin_start": 0.25},
        {"ctx": ctx, "spot": None, "market_drivers": drivers, "margin_start": 0.25},
        {"ctx": ctx, "spot": spot, "market_drivers": {}, "margin_start": 0.25},
        {"ctx": ctx, "spot": spot, "market_drivers": drivers, "margin_start": None},
        {},
    ):
        assert implied_frontier(bad) is None


def test_margin_grid_stays_inside_the_driver_bounds():
    """A 60%-margin company must not be asked what growth it needs at 80%: the
    offsets are clipped to the mstar bound, silently and without dropping the
    whole frontier."""
    ctx = _ctx(margin_start=0.58)
    drivers = _drivers(mstar=0.58)
    spot = _spot_for(ctx, drivers)
    out = implied_frontier(_kernel(ctx, drivers, spot))
    if out is not None:                      # solvable at this margin
        for p in out["points"]:
            assert xe._BOUNDS["mstar"][0] <= p["terminal_margin"] <= xe._BOUNDS["mstar"][1]


def test_interpretation_states_the_tradeoff_not_a_single_number():
    ctx, drivers = _ctx(), _drivers()
    spot = _spot_for(ctx, drivers)
    out = implied_frontier(_kernel(ctx, drivers, spot))
    assert out
    text = out["interpretation"]
    assert "or" in text and "%" in text
    assert "substitutes" in text or "depending on" in text
