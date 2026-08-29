"""The CAGR->g0 bridge must actually hit the CAGR it was asked for.

An analyst authors a five-year CAGR; `disagreement_price` takes a solved driver.
Bridging them requires choosing which of g0/lam absorbs the difference, and this
holds lam and terminal growth at what the price implies. The test that matters
is the round trip: solve for g0, feed it back, get the target CAGR out.
"""
from __future__ import annotations

import math

import pytest

from app.engines.expectations.expectations_inversion import _implied_5y_cagr
from app.engines.expectations.resolve_expectations import _g0_for_cagr


class _Ctx:
    """Minimal stand-in carrying only what _implied_5y_cagr reads."""
    def __init__(self, rev0=1.0e9, g_term=0.03):
        self.rev0 = rev0
        self.g_term = g_term


@pytest.mark.parametrize("target", [0.05, 0.10, 0.199, 0.339, 0.50])
def test_round_trips(target):
    ctx = _Ctx()
    market = {"g0": 0.25, "lam": 0.21, "mstar": 0.55, "T": 5.0}
    g0 = _g0_for_cagr(target, market, ctx)
    assert g0 is not None, f"no solution found for {target}"
    got = _implied_5y_cagr({**market, "g0": g0}, ctx)
    assert got == pytest.approx(target, abs=1e-6)


def test_only_g0_moves():
    """lam, mstar and T must be left exactly as the price has them."""
    ctx = _Ctx()
    market = {"g0": 0.25, "lam": 0.21, "mstar": 0.55, "T": 5.0}
    before = dict(market)
    _g0_for_cagr(0.15, market, ctx)
    assert market == before, "the market driver vector was mutated in place"


def test_unreachable_target_returns_none():
    """Outside what the kernel can express, say so rather than clamping to an
    endpoint and returning a number that does not produce the CAGR asked for."""
    ctx = _Ctx(g_term=0.03)
    market = {"g0": 0.25, "lam": 0.21}
    assert _g0_for_cagr(50.0, market, ctx) is None


def test_bisection_would_fail_if_not_monotone():
    """Mutation guard: assert the property bisection RELIES on. If g0 ever stops
    being monotone in the implied CAGR, the solver is silently wrong and this is
    the test that says why."""
    ctx = _Ctx()
    market = {"g0": 0.0, "lam": 0.21}
    prev = -math.inf
    for g0 in [x / 100.0 for x in range(-50, 200, 5)]:
        cur = _implied_5y_cagr({**market, "g0": g0}, ctx)
        assert cur > prev, f"_implied_5y_cagr not monotone in g0 at {g0}"
        prev = cur
