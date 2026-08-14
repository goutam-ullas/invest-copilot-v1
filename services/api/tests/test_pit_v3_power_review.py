import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v3_power_review as review
from app.fund_policy.pit_v3_power_review import (
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    load_and_validate_pit_v3_power_review,
    validate_pit_v3_power_review,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_pit_v3_power_review(payload)


def test_repository_independent_review_validates_and_rejects_v3_operation():
    assert load_and_validate_pit_v3_power_review() == {
        "valid": True,
        "v3_operational_acceptance": "rejected",
        "v4_required": True,
        "first_discrete_crossing": 58,
        "stable_floor": 63,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_every_reviewed_source_and_relevant_test_is_bound_by_exact_bytes():
    assert set(EXPECTED_BINDINGS) == {
        "power_feasibility_precheck",
        "threshold_loss_budget_proposal",
        "pit_v3_execution_kernel",
        "power_feasibility_tests",
        "threshold_protocol_tests",
        "execution_kernel_tests",
    }
    for binding in EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_any_unfrozen_content_mutation_is_rejected():
    payload = _payload()
    payload["findings"]["discrete_power_interpretation"]["first_discrete_crossing_sample_size"] = 63
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_pit_v3_power_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["pit_v3_execution_kernel"].update(role="unreviewed"),
            "bindings differs",
        ),
        (
            lambda p: p["review_boundary"].update(outcome_values_accessed=True),
            "review boundary differs",
        ),
        (
            lambda p: p["review_boundary"].update(database_accessed=0),
            "review boundary differs",
        ),
        (
            lambda p: p["findings"]["cluster_count_interpretation"].update(
                is_transitive_cluster_output=True
            ),
            "findings differs",
        ),
        (
            lambda p: p["findings"]["cluster_count_interpretation"].update(
                half_open_vs_closed_interval_governance_resolved=True
            ),
            "findings differs",
        ),
        (
            lambda p: p["findings"]["aggregate_count_interpretation"].update(
                aggregate_15_is_unconditional=True
            ),
            "findings differs",
        ),
        (
            lambda p: p["findings"]["discrete_power_interpretation"].update(
                first_sample_size_after_which_power_remains_at_or_above_target=58
            ),
            "findings differs",
        ),
        (
            lambda p: p["findings"]["conjunction_power_interpretation"].update(
                joint_power_analysis_present=True
            ),
            "findings differs",
        ),
        (
            lambda p: p["findings"]["economic_effect_interpretation"].update(
                economically_minimum_worthwhile_effect_bound=True
            ),
            "findings differs",
        ),
        (
            lambda p: p["verdict"].update(v3_threshold_protocol_operational_acceptance="accepted"),
            "verdict differs",
        ),
        (lambda p: p["v4_minimum_requirements"].pop(), "v4 requirements differs"),
        (
            lambda p: p["preserved_gates"].update(calibration_authorized=True),
            "preserved gates differs",
        ),
        (
            lambda p: p["preserved_gates"].update(trades_authorized=0),
            "preserved gates differs",
        ),
    ],
)
def test_semantic_rebinding_cannot_weaken_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_review_boundary_proves_no_empirical_access_or_authority():
    payload = _payload()
    assert all(
        payload["review_boundary"][field] is False
        for field in (
            "outcome_values_accessed",
            "scenario_results_accessed",
            "calibration_run",
            "database_accessed",
            "provider_accessed",
            "parameters_selected_from_results",
        )
    )
    assert all(value is False for value in payload["preserved_gates"].values())
