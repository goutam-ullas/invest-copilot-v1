"""Tests for the power-declaration gate (app/evals/book_registry.py).

The gate exists because two registrations set bars no true effect of the observed size could
clear, and both are recorded as KILLs (N3: power 0.363; arm C: 0.296). Sabotage tests included,
per the policy in test_effective_config.py.
"""
from __future__ import annotations

from app.evals import book_registry as br


def _reg(rid="book:test", **power):
    return {"registration_id": rid, "power": power} if power else {"registration_id": rid}


# --------------------------------------------------------------------- grandfathering
def test_sealed_registrations_are_grandfathered_not_invalidated():
    """Retro-invalidating a committed registration would be the same error as rewriting a seal."""
    for rid in (br.REGISTRATION_ID, br.V2_REGISTRATION_ID, br.MO_REGISTRATION_ID):
        r = br.validate_power_declaration({"registration_id": rid})
        assert r["ok"] is True and r["grandfathered"] is True


def test_grandfather_list_is_closed_by_a_date():
    assert br.POWER_DECLARATION_REQUIRED_FROM == "2026-08-20"
    assert br.REGISTRATION_ID in br.GRANDFATHERED_NO_POWER_DECLARATION


# ------------------------------------------------------------------------- the gate
def test_new_registration_without_a_power_block_is_refused():
    r = br.validate_power_declaration(_reg())
    assert r["ok"] is False and r["reason"] == "no_power_declaration"


def test_incomplete_power_block_is_refused_and_names_what_is_missing():
    r = br.validate_power_declaration(_reg(bar=0.90, n_periods=259))
    assert r["ok"] is False and r["reason"] == "incomplete_power_declaration"
    assert "target_power" in r["missing"]
    assert "observed_fraction|delta_ir" in r["missing"]


def test_n3s_actual_registration_would_have_been_refused():
    """The whole point: this exact design must not pass.

    N3 declared bar 0.90 over 259 months at an effect implying fraction ~0.824.
    """
    r = br.validate_power_declaration(
        _reg("book:n3-replica", bar=0.90, n_periods=259, target_power=0.80,
             observed_fraction=0.824))
    assert r["ok"] is False and r["reason"] == "bar_not_achievable"
    assert r["assessment"]["prob_clear_bar_at_n"] < 0.40
    assert r["assessment"]["years_for_target_power"] > 100


def test_arm_c_registration_would_also_have_been_refused():
    r = br.validate_power_declaration(
        _reg("book:armc-replica", bar=0.90, n_periods=259, target_power=0.80,
             observed_fraction=0.772))
    assert r["ok"] is False and r["assessment"]["prob_clear_bar_at_n"] < 0.35


# -------------------------------------------------------------------------- not inert
def test_a_well_powered_registration_is_ADMITTED():
    """A gate that refuses everything is as useless as one that refuses nothing.

    The NSI increment is the real example: paired, it reaches 80% power in 157 months.
    """
    r = br.validate_power_declaration(
        _reg("book:nsi-paired", bar=0.90, n_periods=259, target_power=0.80,
             observed_fraction=0.9968))
    assert r["ok"] is True
    assert r["assessment"]["achievable"] is True
    assert r["assessment"]["n_for_target_power"] <= 259


def test_gate_responds_to_sample_size():
    """Same effect, more data -> refused becomes admitted. Proves it reads n, not a constant."""
    small = br.validate_power_declaration(
        _reg("book:x", bar=0.90, n_periods=100, target_power=0.80, delta_ir=0.30))
    large = br.validate_power_declaration(
        _reg("book:x", bar=0.90, n_periods=4000, target_power=0.80, delta_ir=0.30))
    assert small["ok"] is False and large["ok"] is True


def test_gate_responds_to_the_bar():
    """Same effect and n, a reachable bar -> admitted. Proves it reads the bar."""
    strict = br.validate_power_declaration(
        _reg("book:y", bar=0.99, n_periods=259, target_power=0.80, observed_fraction=0.90))
    loose = br.validate_power_declaration(
        _reg("book:y", bar=0.60, n_periods=259, target_power=0.80, observed_fraction=0.90))
    assert strict["ok"] is False and loose["ok"] is True


def test_overlapping_observations_shrink_effective_power():
    """block > 1 must make the SAME design harder to justify, not easier."""
    plain = br.validate_power_declaration(
        _reg("book:z", bar=0.90, n_periods=600, target_power=0.80, delta_ir=0.45, block=1.0))
    overlapping = br.validate_power_declaration(
        _reg("book:z", bar=0.90, n_periods=600, target_power=0.80, delta_ir=0.45, block=12.0))
    assert plain["ok"] is True and overlapping["ok"] is False


def test_validator_never_raises_on_malformed_input():
    for bad in ({"registration_id": "book:bad", "power": {"bar": "x", "n_periods": 259,
                                                          "target_power": 0.8,
                                                          "observed_fraction": 0.8}},
                {"registration_id": "book:bad", "power": {"bar": 0.9, "n_periods": -5,
                                                          "target_power": 0.8,
                                                          "observed_fraction": 0.8}}):
        r = br.validate_power_declaration(bad)
        assert isinstance(r, dict) and r["ok"] is False
