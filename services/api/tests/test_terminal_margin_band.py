"""The terminal-margin band is COHORT-RELATIVE, not a global constant.

`_MSTAR_LO/_MSTAR_HI = 0.02, 0.60` (implied_frontier) and the identical pair as
`_BOUNDS["mstar"]` (expectations_inversion) were global while the growth leg was
scored against a per-company reference class. 60% is absurd for a retailer and
unremarkable for semis, so the bound asserted nothing about either — and the
asymmetry produced two measured defects: a 56.2%-margin NVDA clipped every
upward grid offset and got NO frontier at all, and bear/base/bull carried
identical falsifiers because the positions differ by MARGIN and nothing tested
the margin leg.

These tests pin the properties that make the replacement true rather than
merely different:

  * the band is `margin_now + cohort p5..p95`, and it CONTAINS today's margin;
  * the absolute guards can only ever tighten it, never invent a wider one;
  * a high-margin name gets grid points ABOVE today's margin — the NVDA case;
  * a low-margin name's out-of-band grid points are CLAMPED, not dropped, so
    the published range never becomes one-sided (the WMT case);
  * every grid point carries the percentile it ACTUALLY sits at;
  * with the flag off, and for any caller that does not opt in, the bounds are
    byte-identical to the sealed kernel.

No DB, no network, no LLM: the cohort is a fixture, so the arithmetic is the
only thing under test.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import expectations_inversion as xe
from app.engines.expectations import implied_frontier as fr


# A cohort whose 5y margin-change distribution is wide and left-skewed, which is
# what the real ones look like: measured on prod, the global cell (n=2,424) has
# p5 −23.9pp / p95 +28.1pp and Technology (n=457) −28.7pp / +32.3pp.
_QUANTILES = {"p5": -0.24, "p10": -0.14, "p25": -0.05, "p50": -0.01,
              "p75": 0.04, "p90": 0.12, "p95": 0.28}


def _prior(**over):
    d = {"quantiles": dict(_QUANTILES), "cohort_level": "size", "n": 50,
         "mean": -0.01, "sd": 0.18}
    d.update(over)
    return d


@pytest.fixture
def cohort_prior(monkeypatch):
    """Make `get_prior` return the fixture for margin_delta only."""
    def fake(cohort, metric, horizon, conn=None, vintage=None):
        return _prior() if metric == "margin_delta" else None
    monkeypatch.setattr(xe.bre, "get_prior", fake)
    return _prior()


# ---------------------------------------------------------------------------
# The band
# ---------------------------------------------------------------------------

def test_band_is_todays_margin_plus_the_cohort_tails(cohort_prior):
    b = xe.terminal_margin_band(0.617, {"sector": "Technology"}, None)
    assert b["basis"] == "cohort"
    assert b["lo"] == pytest.approx(0.617 - 0.24)
    assert b["hi"] == pytest.approx(0.617 + 0.28)
    # THE point of the change: a 61.7%-margin business is not capped at 60%.
    assert b["hi"] > 0.60
    assert b["cohort_level"] == "size" and b["n"] == 50


def test_the_band_is_anchored_so_the_same_cohort_gives_two_companies_two_bands(
        cohort_prior):
    """One reference class, two margin levels, two bands. This is what carries
    the semis-vs-retailer distinction — the CHANGE is the cohort's statement,
    the LEVEL is the company's own."""
    semis = xe.terminal_margin_band(0.617, {"sector": "Technology"}, None)
    retail = xe.terminal_margin_band(0.062, {"sector": "Technology"}, None)
    assert semis["hi"] > 0.60 > retail["hi"]
    assert retail["hi"] == pytest.approx(0.062 + 0.28)


def test_the_band_always_contains_todays_margin(monkeypatch):
    """A cohort whose whole forward distribution sits on one side of zero would
    otherwise hand the solver a box excluding the company's starting point —
    and the first thing the solve does is clamp the prior mean into it."""
    one_sided = {"p5": 0.05, "p50": 0.10, "p95": 0.20}
    monkeypatch.setattr(xe.bre, "get_prior",
                        lambda *a, **k: _prior(quantiles=one_sided))
    b = xe.terminal_margin_band(0.30, {}, None)
    assert b["lo"] <= 0.30 <= b["hi"]


def test_absolute_guards_only_ever_tighten(monkeypatch):
    monkeypatch.setattr(xe.bre, "get_prior",
                        lambda *a, **k: _prior(quantiles={"p5": -0.90, "p95": 0.90}))
    b = xe.terminal_margin_band(0.50, {}, None)
    assert b["lo"] >= xe._MSTAR_ABS_LO      # a terminal margin <= 0 inverts the
    assert b["hi"] <= xe._MSTAR_ABS_HI      # monotonicity the solve assumes


def test_a_degenerate_cohort_cannot_collapse_the_band(monkeypatch):
    """Otherwise the band closes onto the point solution — the 'a point with
    extra words' failure `_MIN_POINTS` refuses, one layer further down where
    nothing is watching."""
    monkeypatch.setattr(xe.bre, "get_prior",
                        lambda *a, **k: _prior(quantiles={"p5": -0.001, "p95": 0.001}))
    b = xe.terminal_margin_band(0.30, {}, None)
    assert b["hi"] - b["lo"] >= xe._MSTAR_MIN_SPAN - 1e-12


@pytest.mark.parametrize("why, patch", [
    ("no prior", lambda m: m.setattr(xe.bre, "get_prior", lambda *a, **k: None)),
    ("no quantiles", lambda m: m.setattr(
        xe.bre, "get_prior", lambda *a, **k: _prior(quantiles=None))),
    ("prior raises", lambda m: m.setattr(
        xe.bre, "get_prior",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))),
])
def test_missing_or_broken_reference_class_falls_back_and_says_so(
        monkeypatch, why, patch):
    patch(monkeypatch)
    b = xe.terminal_margin_band(0.30, {}, None)
    assert b["basis"] == "global", why
    assert (b["lo"], b["hi"]) == xe._BOUNDS["mstar"]


def test_flag_off_is_the_global_band(monkeypatch, cohort_prior):
    monkeypatch.setattr(xe, "XE_MSTAR_COHORT_BAND_ENABLED", False)
    b = xe.terminal_margin_band(0.617, {}, None)
    assert b["basis"] == "global" and (b["lo"], b["hi"]) == xe._BOUNDS["mstar"]


# ---------------------------------------------------------------------------
# The bounds handed to the solver
# ---------------------------------------------------------------------------

def test_driver_bounds_replaces_mstar_and_nothing_else(cohort_prior):
    b = xe.terminal_margin_band(0.617, {}, None)
    bounds = xe.driver_bounds(b)
    assert bounds["mstar"] == (b["lo"], b["hi"])
    for k in ("g0", "lam", "T"):
        assert bounds[k] == xe._BOUNDS[k]
    # and the module global is not mutated by handing it out
    assert xe._BOUNDS["mstar"] == (0.02, 0.60)


def test_clampd_without_bounds_is_the_sealed_kernel():
    """`evals.assumption_formation` calls `_driver_priors`/`_solve_regularized`
    with no bounds on the apply_fix=False path, and the R1 forward seat was
    sealed on that kernel. A default that silently became cohort-relative would
    move a sealed measurement."""
    assert xe._clampd("mstar", 0.90) == 0.60
    assert xe._clampd("mstar", 0.001) == 0.02
    assert xe._clampd("mstar", 0.90, {"mstar": (0.10, 0.95)}) == 0.90


def test_the_band_policy_is_in_the_kernel_digest():
    """A cohort-banded row and a globally-banded row must not be able to claim
    the same kernel_id — that is the one thing kernel_id exists to prevent."""
    cfg = xe.kernel_config("Technology")
    assert cfg["mstar_band"]["cohort_relative"] is xe.XE_MSTAR_COHORT_BAND_ENABLED
    assert cfg["mstar_band"]["p_lo"] == xe._MSTAR_BAND_P_LO


# ---------------------------------------------------------------------------
# The frontier grid
# ---------------------------------------------------------------------------

def _band(margin_now, quantiles=None):
    q = dict(quantiles or _QUANTILES)
    return {"lo": max(0.02, margin_now + q["p5"]), "hi": min(0.95, margin_now + q["p95"]),
            "basis": "cohort", "quantiles": q, "cohort_level": "size", "n": 50}


def test_grid_is_the_cohort_percentiles_laid_on_todays_margin():
    grid = fr.margin_grid_for(0.617, _band(0.617))
    assert [p for _, p in grid] == sorted(fr._GRID_PERCENTILES)
    # THE NVDA case: points ABOVE today's margin exist, which a 60% ceiling made
    # impossible for exactly the names where "can margin go higher" is live.
    assert any(off > 0 for off, _ in grid)
    assert max(0.617 + off / 100.0 for off, _ in grid) > 0.60


def test_every_grid_point_is_inside_the_band():
    b = _band(0.617)
    for off, _ in fr.margin_grid_for(0.617, b):
        assert b["lo"] - 1e-9 <= 0.617 + off / 100.0 <= b["hi"] + 1e-9


def test_an_out_of_band_point_is_clamped_and_relabelled_not_dropped():
    """The WMT case. A 6.2%-margin business whose cohort p10 is −14pp lands
    under the absolute floor; DROPPING it makes the grid upward-only, which is
    the same one-sidedness this change removes for high-margin names, wearing
    the other sign."""
    b = _band(0.062)
    assert b["lo"] == pytest.approx(0.02)          # floored, not 0.062 − 0.24
    grid = fr.margin_grid_for(0.062, b)
    downside = [(off, p) for off, p in grid if off < 0]
    assert downside, grid
    off, pctl = downside[0]
    assert 0.062 + off / 100.0 == pytest.approx(b["lo"])
    # relabelled: it is no longer at p10, and it says so.
    assert pctl is not None and pctl > min(fr._GRID_PERCENTILES)


def test_grid_falls_back_to_the_fixed_ladder_without_a_reference_class():
    grid = fr.margin_grid_for(0.25, {"basis": "global", "lo": 0.02, "hi": 0.60})
    assert [p for _, p in grid] == [None] * len(grid)
    assert [off for off, _ in grid] == fr.margin_offsets_for(0.25)


def test_a_flat_cohort_does_not_produce_duplicate_grid_points():
    flat = {"p5": -0.001, "p10": 0.0, "p25": 0.0, "p50": 0.0,
            "p75": 0.0, "p90": 0.0, "p95": 0.001}
    grid = fr.margin_grid_for(0.30, _band(0.30, flat))
    # deduped below _MIN_POINTS -> the fixed ladder, not a padded cohort grid
    assert [p for _, p in grid] == [None] * len(grid)


# ---------------------------------------------------------------------------
# End to end through implied_frontier
# ---------------------------------------------------------------------------

def _ctx(**over):
    base = dict(rev0=10_000.0, margin_start=0.617, capex=0.05, nwc=0.02,
                tax=0.21, net_debt=1_000.0, shares=1_000.0, wacc=0.09,
                g_term=0.025, midyear=False)
    base.update(over)
    return xe._Ctx(**base)


def test_a_high_margin_name_gets_a_frontier_instead_of_nothing():
    """NVDA, reduced to arithmetic: 61.7% start. Under the global band every
    offset from 0pp up was clipped, two points survived against `_MIN_POINTS`
    of 3, and the symbol was served with a percentile and a required path but
    no frontier, no scenarios and no falsifiers."""
    ctx = _ctx(margin_start=0.617)
    drivers = {"g0": 0.20, "lam": 0.25, "mstar": 0.617, "T": 4.0}
    spot = xe.implied_price(drivers, ctx)
    kernel = {"ctx": ctx, "spot": spot, "market_drivers": drivers,
              "margin_start": 0.617, "margin_band": _band(0.617)}

    out = fr.implied_frontier(kernel)
    assert out is not None and len(out["points"]) >= fr._MIN_POINTS
    assert out["margin_band"]["basis"] == "cohort"
    assert all(p["margin_percentile"] is not None for p in out["points"])
    # the substitution still has the right sign: more margin, less growth
    ordered = sorted(out["points"], key=lambda p: p["terminal_margin"])
    cagrs = [p["implied_5y_cagr"] for p in ordered]
    assert cagrs == sorted(cagrs, reverse=True), ordered


def test_the_same_kernel_without_a_band_is_unchanged():
    """A caller that predates the band gets exactly the old behaviour."""
    ctx = _ctx(margin_start=0.25)
    drivers = {"g0": 0.08, "lam": 0.25, "mstar": 0.25, "T": 4.0}
    spot = xe.implied_price(drivers, ctx)
    base = {"ctx": ctx, "spot": spot, "market_drivers": drivers,
            "margin_start": 0.25}
    a = fr.implied_frontier(base)
    b = fr.implied_frontier({**base, "margin_band": None})
    assert a is not None
    assert [p["implied_5y_cagr"] for p in a["points"]] == \
           [p["implied_5y_cagr"] for p in b["points"]]
    assert all(p["margin_percentile"] is None for p in a["points"])
