"""The `scales_off` VARIANT parameter — `_exit_mult_scale_override`.

The ten `XE_FV_EXIT_MULT_SCALE_BY_SECTOR` constants carry ~12pp of a ~36pp
below-spot level bias and their derivation exists nowhere in the repo. Whether
they should be 1.0 is not settleable by inspection, so the alternative is to run a
`scales_off` variant beside the published one and let outcomes arbitrate.

These tests pin the two properties the variant needs to be worth anything, and
the second one is the one that matters:

1. **The default is byte-identical.** Absent an override nothing changes, so
   turning the capability on cannot move a published number.
2. **The override is NOT INERT.** This is the failure this repo has now hit
   twice — `build_pit_kernel` silently could not fire fix C and would have
   reported a confident false null (`ce07452a`), and the arm sampler scored zero
   sensitivity comparisons while reporting a pass. A variant parameter that is
   threaded but never reaches the arithmetic produces "no difference" and looks
   like evidence. So each test asserts the value actually MOVES, in the direction
   the mechanism implies, at every layer it is threaded through.

Pure functions, no DB, no LLM.
"""
from __future__ import annotations

import copy

import pytest

from app.engines import forward_model as fm
from app.engines.expectations import forecast_aggregator as fa


# The production map. It lives ONLY as a Fly env var — that IS the provenance
# gap `_exit_mult_scale_for_sector` documents — so a test that does not set it
# runs with every scale at 1.0 and an override of 1.0 becomes a no-op. Every
# "not inert" assertion below would then pass VACUOUSLY. Setting it here is what
# makes this file test the mechanism rather than the absence of a config.
PROD_SCALES = ("Health Care:0.35,Communication Services:0.60,Industrials:0.65,"
               "Energy:0.70,Financials:0.75,Information Technology:0.78,"
               "Consumer Staples:0.85,Consumer Discretionary:0.90,"
               "Utilities:0.95,Materials:1.00")


@pytest.fixture(autouse=True)
def _prod_sector_scales(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", PROD_SCALES)


def test_the_fixture_actually_installs_the_scales():
    """Guards the guard. If `normalize_sector` ever stops resolving these labels
    the map silently empties and every test in this file goes vacuous."""
    assert fm._exit_mult_scale_for_sector("Health Care") == pytest.approx(0.35)
    assert fm._exit_mult_scale_for_sector("Industrials") == pytest.approx(0.65)
    assert fm._exit_mult_scale_for_sector("Materials") == pytest.approx(1.00)


def _prior(sector="Health Care", **over):
    """A well-behaved profitable name. Health Care by default because it carries
    the most extreme production scale (0.35), so an inert override is loudest."""
    base = dict(
        rev0=1000.0, margin=0.30, shares=100.0, spot=40.0, net_debt=0.0,
        wacc=0.09, beta=1.1,
    )
    base.update(over)
    return {
        "ok": True, "invertible": True, "symbol": "T", "sector": sector,
        "ctx": {"rev0": base["rev0"], "margin_start": base["margin"], "capex": 0.04,
                "nwc": 0.02, "tax": 0.21, "net_debt": base["net_debt"],
                "shares": base["shares"], "wacc": base["wacc"],
                "g_term": 0.025, "midyear": True, "spot": base["spot"]},
        "params": {
            "growth_y1": {"mean": 0.10, "sd": 0.05},
            "growth_2_5": {"mean": 0.07, "sd": 0.06, "r_direct": 0.05},
            "margin": {"mstar_mean": base["margin"], "mstar_sd": 0.04,
                       "op_leverage_beta": 0.2, "ramp_years": 5.0},
            # A terminal exit multiple must be present, or the scale has nothing
            # to scale and every test below would pass vacuously.
            "terminal": {"g_mean": 0.025, "g_sd": 0.004, "cap": 0.042,
                         "exit_multiple": 14.0, "exit_multiple_sd": 1.0,
                         "_sector": sector},
            "wacc": {"base": base["wacc"], "erp": 0.055, "beta": base["beta"],
                     "rf": 0.042, "size_premium": 0.0},
        },
        "glide": {"target": 0.025},
        "rerating": {"current_multiple": None, "own_through_cycle_multiple": None,
                     "n_years": 6},
        "carry": {"shareholder_yield": 0.02},
    }


def _p50(prior, seed=12345, n=2000):
    d = fm.run_dcf_distribution(prior, n=n, seed=seed)
    assert d.get("ok") and d.get("invertible"), d
    return d["quantiles"]["p50"]


# ---------------------------------------------------------------------------
# 1. absent an override, nothing moves
# ---------------------------------------------------------------------------

def test_no_override_is_byte_identical():
    p = _prior()
    a = fm.run_dcf_distribution(p, n=2000, seed=12345)
    b = fm.run_dcf_distribution(copy.deepcopy(p), n=2000, seed=12345)
    assert a["quantiles"] == b["quantiles"]
    # explicit None must behave exactly like absent
    q = copy.deepcopy(p)
    q["params"]["terminal"]["_exit_mult_scale_override"] = None
    assert fm.run_dcf_distribution(q, n=2000, seed=12345)["quantiles"] == a["quantiles"]


def test_a_garbage_override_falls_back_rather_than_raising():
    """Engine convention: never raise to the caller. A non-numeric override must
    degrade to the configured scale, not blow up a product read."""
    p = _prior()
    base = _p50(p)
    q = copy.deepcopy(p)
    q["params"]["terminal"]["_exit_mult_scale_override"] = "not-a-number"
    assert _p50(q) == base


# ---------------------------------------------------------------------------
# 2. the override is NOT inert — the load-bearing half
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sector", ["Health Care", "Industrials", "Information Technology"])
def test_override_moves_the_distribution_at_every_scaled_sector(sector):
    p = _prior(sector=sector)
    configured = _p50(p)
    q = copy.deepcopy(p)
    q["params"]["terminal"]["_exit_mult_scale_override"] = 1.0
    off = _p50(q)
    # scales_off removes a SUPPRESSION, so fair value must rise. If the two are
    # equal the parameter is threaded but never reaches the arithmetic — the
    # false-null shape this file exists to prevent.
    assert off != configured, (sector, off, configured)
    assert off > configured, (sector, off, configured)


def test_the_override_is_monotone_in_the_scale():
    p = _prior()
    vals = []
    for s in (0.35, 0.70, 1.00, 1.30):
        q = copy.deepcopy(p)
        q["params"]["terminal"]["_exit_mult_scale_override"] = s
        vals.append(_p50(q))
    assert vals == sorted(vals), vals
    assert vals[-1] > vals[0]


def test_override_survives_the_aggregators_deepcopy():
    """The variant reaches the aggregator's SECOND MC pass by riding on the prior.
    `_apply_posterior_to_prior` deepcopies and rewrites only means/sds, so the
    override must come out the other side — if it did not, the posterior pass
    would silently price the published variant while the row claimed otherwise."""
    p = _prior()
    p["params"]["terminal"]["_exit_mult_scale_override"] = 1.0
    posteriors = {
        "growth_y1": {"mean": 0.11, "sd": 0.05},
        "margin": {"mean": 0.31, "sd": 0.04},
    }
    out = fa._apply_posterior_to_prior(p, posteriors)
    assert out["params"]["terminal"]["_exit_mult_scale_override"] == 1.0
    # and it still bites after the copy
    stripped = copy.deepcopy(out)
    stripped["params"]["terminal"].pop("_exit_mult_scale_override")
    assert _p50(out) > _p50(stripped)


def test_unscaled_sector_is_unaffected_by_an_override_of_one():
    """Materials sits at 1.00 in production, so forcing 1.0 is a no-op there. This
    is the control: if it moved, the override would be doing something other than
    replacing the sector scale."""
    p = _prior(sector="Materials")
    q = copy.deepcopy(p)
    q["params"]["terminal"]["_exit_mult_scale_override"] = 1.0
    # equal only if the configured Materials scale is itself 1.0 — assert that
    # premise rather than assuming it, so an env change fails loudly here.
    if fm._exit_mult_scale_for_sector("Materials") == 1.0:
        assert _p50(q) == _p50(p)
    else:
        pytest.skip("Materials scale is not 1.0 in this environment")


# ---------------------------------------------------------------------------
# 3. the parameter is threaded, not just accepted
# ---------------------------------------------------------------------------

def test_build_distribution_writes_the_override_onto_the_prior():
    """`prior_assembler.build_distribution` must place the value where
    `run_dcf_distribution` reads it. Asserted on the signature + the write, since
    the function itself needs a DB."""
    import inspect
    from app.engines.expectations import prior_assembler as pa
    sig = inspect.signature(pa.build_distribution)
    assert "exit_mult_scale" in sig.parameters
    assert sig.parameters["exit_mult_scale"].default is None
    src = inspect.getsource(pa.build_distribution)
    assert '"_exit_mult_scale_override"' in src
    assert "float(exit_mult_scale)" in src


def test_run_symbol_accepts_and_records_the_variant():
    import inspect
    from app.engines.expectations import expectations_pipeline as ep
    sig = inspect.signature(ep.run_symbol)
    assert "exit_mult_scale" in sig.parameters
    assert sig.parameters["exit_mult_scale"].default is None
    src = inspect.getsource(ep.run_symbol)
    # forwarded to the prior build...
    assert "exit_mult_scale=exit_mult_scale" in src
    # ...and recorded on the result, so a stored row can say which variant it is
    assert '"exit_mult_scale_variant"' in src
