"""Tests for app/evals/design_power.py.

The load-bearing tests validate against numbers RECORDED IN THE REPO before this module
existed, so they are a genuine external check rather than a self-consistency check:

  * N3 exclusion book (`prereg-exclusion-book-v1.md` / `result-exclusion-book-v1.md`):
    observed bootstrap fraction 0.824 against a 0.90 bar at 259 monthly anchors, with
    "bootstrapped power at the observed effect: 0.842 @259mo, 0.912 @518, 0.954 @777".
  * Arm C score calibration (`prereg-score-calibration-v1.md`): 0.772 against 0.90.
"""
from __future__ import annotations

import math

import pytest

from app.evals import design_power as dp


# --------------------------------------------------------------------------- basics
def test_norm_ppf_inverts_norm_cdf():
    for p in (0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.975, 0.99):
        assert dp.norm_cdf(dp.norm_ppf(p)) == pytest.approx(p, abs=1e-6)


def test_norm_ppf_rejects_out_of_range():
    for bad in (0.0, 1.0, -0.1, 1.5):
        with pytest.raises(ValueError):
            dp.norm_ppf(bad)


def test_t_scales_as_sqrt_n():
    """The sqrt(n) scaling is the model's load-bearing assumption. Quadrupling n doubles t."""
    t_ref = dp.t_from_fraction(0.842)
    f4 = dp.expected_fraction_at(t_ref, 259, 259 * 4)
    assert dp.norm_ppf(f4) == pytest.approx(2.0 * t_ref, rel=1e-6)


# ------------------------------------------------------- reproduce the recorded N3 ladder
def test_reproduces_recorded_n3_power_ladder():
    """0.842 @259mo must carry to ~0.912 @518 and ~0.954 @777, as recorded."""
    t_ref = dp.t_from_fraction(0.842)
    assert dp.expected_fraction_at(t_ref, 259, 518) == pytest.approx(0.912, abs=0.012)
    assert dp.expected_fraction_at(t_ref, 259, 777) == pytest.approx(0.954, abs=0.012)


def test_n3_bar_was_not_achievable():
    """The recorded design error, now detected mechanically."""
    a = dp.assess_bar(bar=0.90, n_periods=259, observed_fraction=0.824,
                      target_power=0.80, label="N3 exclusion book")
    assert a["ok"] is True
    assert a["achievable"] is False
    assert "NOT ACHIEVABLE" in a["verdict"]
    # Power at the observed effect is far below the bar it was asked to clear.
    assert a["prob_clear_bar_at_n"] < 0.50
    # And the honest requirement is decades of data.
    assert a["years_for_target_power"] > 40


def test_expected_fraction_and_power_are_different_quantities():
    """Conflating them is the trap the module exists to prevent.

    At N3's effect the EXPECTED fraction reaches 0.90 far sooner than the PROBABILITY of
    clearing 0.90 reaches 0.80 — the recorded '~43 years' is the flattering number.
    """
    a = dp.assess_bar(bar=0.90, n_periods=259, observed_fraction=0.824)
    assert a["n_for_expected_fraction_to_reach_bar"] < a["n_for_target_power"]
    assert a["prob_clear_bar_at_n"] < a["expected_fraction_at_n"]


def test_arm_c_bar_was_not_achievable():
    a = dp.assess_bar(bar=0.90, n_periods=259, observed_fraction=0.772,
                      label="arm C score calibration")
    assert a["achievable"] is False
    assert a["prob_clear_bar_at_n"] < 0.40


# ------------------------------------------------------------------ the gate is not inert
def test_gate_admits_a_genuinely_well_powered_design():
    """A guard that always fails is as useless as one that always passes.

    This is the `inert guard` lesson applied to this module: an assessment that returned
    NOT ACHIEVABLE unconditionally would pass every test above while being worthless.
    """
    a = dp.assess_bar(bar=0.90, n_periods=600, observed_fraction=0.999,
                      label="strong effect, long sample")
    assert a["achievable"] is True
    assert "ACHIEVABLE" in a["verdict"] and "NOT ACHIEVABLE" not in a["verdict"]
    assert a["prob_clear_bar_at_n"] > 0.80
    assert a["n_for_target_power"] <= a["n_periods"]


def test_achievability_is_monotone_in_sample_size():
    """More data can only help. Catches a sign or inversion error in required_n."""
    t_ref = dp.t_from_fraction(0.824)
    powers = [dp.prob_clear_bar(t_ref, 259, n, 0.90) for n in (259, 518, 1036, 2072)]
    assert powers == sorted(powers)
    assert powers[0] < powers[-1]


# ---------------------------------------------------------------------- IR seeding + block
def test_t_from_ir_matches_the_n3_effect_size():
    """N3's IR difference was ~0.164 (0.784 vs 0.620) over 259 months.

    Seeding from the IR must land near the effect implied by the recorded fraction — two
    independent routes to the same number.
    """
    t_ir = dp.t_from_ir(0.164, 259, periods_per_year=12.0)
    t_frac = dp.t_from_fraction(0.824)
    assert t_ir == pytest.approx(t_frac, abs=0.25)


def test_block_correction_shrinks_effective_sample():
    """Overlapping observations must not be counted as independent.

    block=12 (monthly anchors, 365d holds) cuts effective n by 12, so t falls by sqrt(12).
    """
    t_plain = dp.t_from_ir(0.5, 240, block=1.0)
    t_block = dp.t_from_ir(0.5, 240, block=12.0)
    assert t_block == pytest.approx(t_plain / math.sqrt(12.0), rel=1e-9)
    a_plain = dp.assess_bar(bar=0.90, n_periods=240, delta_ir=0.5, block=1.0)
    a_block = dp.assess_bar(bar=0.90, n_periods=240, delta_ir=0.5, block=12.0)
    assert a_block["prob_clear_bar_at_n"] < a_plain["prob_clear_bar_at_n"]


# ------------------------------------------------------------------------------- hygiene
def test_assess_bar_requires_an_effect():
    a = dp.assess_bar(bar=0.90, n_periods=259)
    assert a["ok"] is False and "observed_fraction" in a["reason"]


def test_assess_bar_never_raises_on_bad_input():
    for kwargs in ({"bar": 0.9, "n_periods": 0, "observed_fraction": 0.8},
                   {"bar": 1.0, "n_periods": 259, "observed_fraction": 0.8},
                   {"bar": 0.9, "n_periods": 259, "observed_fraction": 1.5}):
        a = dp.assess_bar(**kwargs)
        assert isinstance(a, dict) and "ok" in a


def test_format_assessment_renders_both_quantities():
    out = dp.format_assessment(dp.assess_bar(bar=0.90, n_periods=259, observed_fraction=0.824))
    assert "P(clear bar)" in out and "this is power" in out
    assert "NOT ACHIEVABLE" in out
