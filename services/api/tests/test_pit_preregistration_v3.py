import copy
import json

import pytest

from app.fund_policy import pit_preregistration_v3 as prereg
from app.fund_policy.pit_preregistration_v3 import DEFAULT_PATH, load_and_validate_pit_preregistration_v3, validate_pit_preregistration_v3


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(prereg, "CANONICAL_SHA256", prereg.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_pit_preregistration_v3(payload)


def test_repository_preregistration_v3_validates():
    assert load_and_validate_pit_preregistration_v3() == {"valid": True, "status": "withheld", "predictors": 4, "loss_dimensions": 6, "primary_hypotheses": 4, "outcome_access_authorized": False, "calibration_authorized": False}


def test_rejects_canonical_mutation():
    payload = _payload()
    payload["factor_contract"]["credit_source"] = "BAA10Y"
    with pytest.raises(ValueError, match="frozen content"):
        validate_pit_preregistration_v3(payload)


@pytest.mark.parametrize(("mutate", "message"), [
    (lambda p: p["bindings"].pop("walk_forward_design"), "binding set differs"),
    (lambda p: p.update(owner_profile_id="another_owner"), "identity contract differs"),
    (lambda p: p.update(status="executable"), "identity contract differs"),
    (lambda p: p["bindings"]["joint_calibration_code"].update(role="normative_execution_code"), "binding joint_calibration_code differs"),
    (lambda p: p["walk_forward_contract"].update(primary_outcome_horizons_months=[3, 6, 12]), "walk-forward contract differs"),
    (lambda p: p["walk_forward_contract"].update(primary_outcome_horizons_months=[12.0]), "walk-forward contract differs"),
    (lambda p: p["walk_forward_contract"].update(primary_hypothesis_family_size=12), "walk-forward contract differs"),
    (lambda p: p["walk_forward_contract"].update(multiple_testing="uncorrected"), "walk-forward contract differs"),
    (lambda p: p["factor_contract"].update(all_sources_transformations_horizon_operators_and_known_by_rules="optional"), "factor contract differs"),
    (lambda p: p["factor_contract"].update(known_by_reconstruction_required=1), "factor contract differs"),
    (lambda p: p["scenario_contract"]["ordered_scenario_horizon_pairs"].append({"scenario_id": "goldilocks", "horizon_months": 12}), "scenario contract differs"),
    (lambda p: p["scenario_contract"].update(live_prediction_or_allocation_use_authorized=True), "scenario contract differs"),
    (lambda p: p["outcome_contract"].update(ordered_loss_vector=["cash"] * 6), "outcome contract differs"),
    (lambda p: p["outcome_contract"].update(role="predictor_targets"), "outcome contract differs"),
    (lambda p: p["implementation_contract"].update(conforming_v3_execution_code_bound=True), "implementation contract differs"),
    (lambda p: p["implementation_contract"].update(conforming_v3_execution_code_bound=0), "implementation contract differs"),
    (lambda p: p["threshold_and_loss_budget_contract"]["required_outputs"].pop(), "threshold contract differs"),
    (lambda p: p["ordering_clarification"].update(outcome_value_access_calibration_and_admission_may_precede_FX_resolution=True), "ordering clarification differs"),
    (lambda p: p["execution_gate"].update(synthetic_golden_tests_complete=True), "execution gates differ"),
    (lambda p: p["results_blind_controls"].update(outcome_values_accessed=0), "results-blind controls differs"),
    (lambda p: p["authority"].update(live_scenario_prediction_authorized=True), "authority differs"),
])
def test_semantic_rebinding_remains_fail_closed(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_all_value_execution_and_trading_gates_remain_closed():
    payload = _payload()
    assert payload["implementation_contract"]["conforming_v3_execution_code_bound"] is False
    assert payload["scenario_contract"]["live_prediction_or_allocation_use_authorized"] is False
    assert payload["outcome_contract"]["same_timestamp_FX_alignment_resolved"] is False
    assert payload["authority"]["calibration_authorized"] is False
    assert payload["authority"]["trades_authorized"] is False
