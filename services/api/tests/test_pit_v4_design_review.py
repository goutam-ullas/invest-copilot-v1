import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v4_design_review as review
from app.fund_policy.pit_v4_design_review import DEFAULT_PATH, load_and_validate_pit_v4_design_review, validate_pit_v4_design_review


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_rejects_execution():
    assert load_and_validate_pit_v4_design_review() == {
        "valid": True,
        "verdict": "executable_preregistration_rejected",
        "P0_findings": 2,
        "remediation_gates_unmet": 20,
        "outcome_access_authorized": False,
        "regime_timing_weight": 0.0,
        "trades_authorized": False,
    }


def test_review_binds_exact_unchanged_v4_candidate_bytes():
    payload = _payload()
    binding = payload["bindings"]["pit_v4_design_candidate"]
    candidate = review.REPO_ROOT / binding["path"]
    assert hashlib.sha256(candidate.read_bytes()).hexdigest() == "78451fed8b5296eb63faaace792234b0ef93d99ab9ab0c59d5f63ec603f9e3aa"


def test_canonical_mutation_is_rejected():
    payload = _payload()
    payload["verdict"]["outcome_access_accepted"] = True
    with pytest.raises(ValueError, match="canonical content"):
        validate_pit_v4_design_review(payload)


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p["bindings"]["pit_v4_design_candidate"].update(role="replacement_candidate"), "binding identity differs"),
        (lambda p: p["review_boundary"].update(outcome_observation_values_accessed=True), "no-outcome-access attestation differs"),
        (lambda p: p["review_boundary"].update(provider_series_values_fetched=0), "no-outcome-access attestation differs"),
        (lambda p: p["verdict"].update(executable_preregistration_accepted=True), "rejection verdict differs"),
        (lambda p: p["P0_findings"][0].update(severity="P1"), "P0 findings differ"),
        (lambda p: p["P0_findings"][0].update(finding="no lookahead"), "lookahead finding differs"),
        (lambda p: p["sample_feasibility"].update(maximum_complete_12_month_development_outer_blocks=3), "sample infeasibility differs"),
        (lambda p: p["sample_feasibility"].update(current_design_sample_gate_passed=0), "sample infeasibility differs"),
        (lambda p: p["required_remediation_gates"].update(forecast_origin_feature_contract="complete"), "remediation gates differ"),
        (lambda p: p["required_remediation_gates"].pop("joint_false_positive_and_power_simulation"), "remediation gates differ"),
        (lambda p: p["preserved_authority"].update(regime_timing_deployable_weight=0), "authority differs"),
        (lambda p: p["preserved_authority"].update(allocation_authorized=True), "authority differs"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority differs"),
    ],
)
def test_semantic_mutation_attacks_fail_closed(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_pit_v4_design_review(payload)
