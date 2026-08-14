import copy
import json

import pytest

from app.fund_policy import pit_v4_design as design
from app.fund_policy.pit_v4_design import DEFAULT_PATH, load_and_validate_pit_v4_design, validate_pit_v4_design


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_v4_design_validates_and_remains_withheld():
    assert load_and_validate_pit_v4_design() == {"valid": True, "status": "withheld_design_candidate", "primary_hypotheses": 1, "outcomes": 6, "source_value_fetch_authorized": False, "outcome_access_authorized": False, "regime_timing_weight": 0.0}


def test_canonical_mutation_is_rejected():
    payload = _payload(); payload["decision_mapping"]["deployable_regime_timing_weight"] = 0.01
    with pytest.raises(ValueError, match="frozen candidate content"):
        validate_pit_v4_design(payload)


@pytest.mark.parametrize("mutate,message", [
    (lambda p: p.update(owner_profile_id="other"), "identity differs"),
    (lambda p: p["results_blind_boundary"].update(outcome_values_accessed=0), "results-blind boundary differs"),
    (lambda p: p["primary_research_question"].update(primary_hypothesis_count=4), "primary question differs"),
    (lambda p: p["primary_research_question"].update(outcome_interval_semantics="closed"), "primary question differs"),
    (lambda p: p["walk_forward_contract"].update(regularization_grid=[0.01, 1.0]), "walk-forward contract differs"),
    (lambda p: p["loss_and_inference_candidate"].update(small_sample_calibration_simulation_complete=True), "prematurely freezes inference"),
    (lambda p: p["scenario_diagnostics"].update(scenario_specific_tilt_authority=True), "scenario authority differs"),
    (lambda p: p["cross_country_external_robustness"].update(value_acquisition_authorized=True), "panel authority differs"),
    (lambda p: p["decision_mapping"].update(deployable_regime_timing_weight=0.01), "decision mapping differs"),
    (lambda p: p["authority"].update(outcome_value_access_authorized=True), "authority differs"),
])
def test_semantic_rebinding_remains_fail_closed(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload()); mutate(payload)
    monkeypatch.setattr(design, "CANONICAL_SHA256", design.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_pit_v4_design(payload)
