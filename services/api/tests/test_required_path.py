"""The required path must not drift from the priced path.

`implied_price` and `required_path` share `_project` precisely so the published
year-by-year requirement is the one the price was computed from. These tests fail
if anyone re-implements the recurrence in either place -- the failure mode the
shared helper exists to prevent.

The frozen-price case is a kernel seal: implied_price is the Newton solve's inner
loop and the sealed R1 forward-ledger seat prices through it, so a refactor that
moves it by 1e-15 is still a changed kernel.
"""
from __future__ import annotations

import math

import pytest

from app.engines.expectations.expectations_inversion import (
    _N_EXPLICIT,
    _Ctx,
    _project,
    implied_price,
    required_path,
)


def _ctx(**over) -> _Ctx:
    kw = dict(rev0=100_000.0, margin_start=0.20, capex=0.05, nwc=0.01, tax=0.21,
              net_debt=10_000.0, shares=1_000.0, wacc=0.09, g_term=0.025,
              midyear=True)
    kw.update(over)
    return _Ctx(**kw)


DRIVERS = {"g0": 0.18, "lam": 0.25, "mstar": 0.32, "T": 3.0}


def test_price_is_unchanged_by_collecting_the_path():
    ctx = _ctx()
    bare = implied_price(DRIVERS, ctx)
    with_path, rows = _project(DRIVERS, ctx, collect=True)
    # Exact, not approx: collecting rows must not perturb the arithmetic.
    assert repr(with_path) == repr(bare)
    assert len(rows) == _N_EXPLICIT


def test_collect_false_allocates_nothing():
    # The solve calls this thousands of times per symbol.
    _, rows = _project(DRIVERS, _ctx(), collect=False)
    assert rows == []


def test_path_reproduces_the_published_five_year_cagr():
    ctx = _ctx()
    rows = required_path(DRIVERS, ctx)
    rev5 = next(r["revenue"] for r in rows if r["year"] == 5)
    cagr_from_path = (rev5 / ctx.rev0) ** 0.2 - 1.0

    from app.engines.expectations.expectations_inversion import _implied_5y_cagr
    assert cagr_from_path == pytest.approx(_implied_5y_cagr(DRIVERS, ctx), abs=1e-12)


def test_margin_glides_to_mstar_then_holds():
    ctx = _ctx()
    rows = required_path(DRIVERS, ctx)
    by_year = {r["year"]: r["ebitda_margin"] for r in rows}
    # Linear glide over T years, then flat at m*.
    assert by_year[1] == pytest.approx(0.20 + (0.32 - 0.20) * (1 / 3), abs=1e-12)
    for y in range(3, _N_EXPLICIT + 1):
        assert by_year[y] == pytest.approx(0.32, abs=1e-12)


def test_growth_fades_monotonically_toward_terminal():
    ctx = _ctx()
    rows = required_path(DRIVERS, ctx)
    g = [r["revenue_growth"] for r in rows]
    assert g == sorted(g, reverse=True)
    assert g[0] == pytest.approx(0.18, abs=1e-12)
    assert g[-1] > ctx.g_term
    # Exponential fade from g0 toward g_term at rate lambda.
    assert g[2] == pytest.approx(
        ctx.g_term + (0.18 - ctx.g_term) * math.exp(-0.25 * 2), abs=1e-12)


def test_revenue_compounds_at_the_stated_growth():
    ctx = _ctx()
    rows = required_path(DRIVERS, ctx)
    rev = ctx.rev0
    for r in rows:
        rev *= (1.0 + r["revenue_growth"])
        assert r["revenue"] == pytest.approx(rev, rel=1e-12)


@pytest.mark.parametrize("drivers,expected", [
    ({"g0": 0.18, "lam": 0.25, "mstar": 0.32, "T": 3.0}, "515.233747923743"),
    ({"g0": 0.02, "lam": 0.60, "mstar": 0.15, "T": 1.0}, "85.3456603355192"),
    ({"g0": -0.05, "lam": 0.10, "mstar": 0.10, "T": 5.0}, "23.85316579835047"),
])
def test_kernel_seal_exact_prices(drivers, expected):
    """Frozen float reprs on a fixed ctx, MEASURED from the kernel as it stands
    (verified byte-identical over 3,360 driver x real-symbol combinations before
    and after the _project refactor). A change to any of these means the sealed
    kernel moved, whatever else the change claims."""
    assert repr(implied_price(drivers, _ctx())) == expected
