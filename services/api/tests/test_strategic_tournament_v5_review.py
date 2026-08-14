from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import strategic_tournament_v5_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_review_validates_and_records_rejection_and_applicability() -> None:
    assert review.load_and_validate_strategic_tournament_v5_review() == {
        "valid": True,
        "verdict": "strategic_tournament_v5_kernel_and_inference_preregistration_rejected",
        "P1_findings": 7,
        "P2_findings": 1,
        "P3_findings": 1,
        "family_count": 7,
        "configuration_count": 45,
        "exact_eligible_months": 148,
        "available_outer_folds": 3,
        "required_outer_folds": 5,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_reviewed_and_applicability_packages() -> None:
    payload = _payload()
    assert set(payload["bindings"]) == set(review.EXPECTED_BINDINGS)
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_verified_structure_and_what_passed_are_exact() -> None:
    verified = _payload()["verified_components"]
    assert verified["family_count"] == 7
    assert verified["ordered_configuration_counts"] == [2, 2, 4, 4, 1, 16, 16]
    assert verified["total_configuration_count"] == 45
    assert verified["deterministic_full_replay_verified"] is True
    assert verified["past_only_rolling_estimation_under_canonical_schedules"] is True
    assert verified["common_initialization_drift_first_transition_and_30bps_cost_arithmetic_internally_consistent"] is True


def test_N148_three_of_five_constraint_is_fail_closed() -> None:
    applicability = _payload()["current_applicability"]
    assert applicability["governed_exact_eligible_return_months"] == 148
    assert applicability["available_outer_folds"] == 3
    assert applicability["required_outer_folds"] == 5
    assert applicability["minimum_additional_eligible_return_months_for_current_five_fold_target"] == 24
    assert applicability["current_five_fold_design_calendar_feasible"] is False
    assert applicability["kernel_remediation_alone_can_make_design_applicable"] is False


def test_all_findings_severities_and_rejection_are_exact() -> None:
    payload = _payload()
    assert [finding["severity"] for finding in payload["findings"].values()] == ["P1"] * 7 + ["P2", "P3"]
    assert payload["severity_counts"] == {"P0": 0, "P1": 7, "P2": 1, "P3": 1}
    assert payload["verdict"]["v5_kernel_accepted_as_synthetic_executor_foundation"] is False
    assert payload["verdict"]["v5_preregistration_accepted_for_inference_work"] is False


def test_review_boundary_and_zero_authority_posture_are_preserved() -> None:
    payload = _payload()
    assert payload["preserved_authority"] == review.EXPECTED_AUTHORITY
    assert payload["preserved_authority"]["synthetic_non_empirical_testing_only"] is True
    assert all(value is False for key, value in payload["preserved_authority"].items() if key != "synthetic_non_empirical_testing_only")
    assert payload["review_boundary"]["outcome_values_accessed"] is False
    assert payload["review_boundary"]["price_NAV_FX_or_return_values_accessed"] is False
    assert payload["review_boundary"]["reviewed_source_files_edited"] is False


@pytest.mark.parametrize("section", list(review.EXPECTED_SECTION_SHA256))
def test_every_section_is_protected_after_top_level_rebind(monkeypatch: pytest.MonkeyPatch, section: str) -> None:
    payload = copy.deepcopy(_payload())
    if isinstance(payload[section], dict):
        payload[section]["unauthorized_extra"] = True
    else:
        payload[section].append("unauthorized_extra")
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=f"{section} differs"):
        review.validate_strategic_tournament_v5_review(payload, verify_bound_files=False)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p.update(owner_profile_id="different_owner"), "identity differs"),
        (lambda p: p["bindings"]["strategic_tournament_v5_kernel"].update(role="mutable"), "bindings differs"),
        (lambda p: p["severity_counts"].update(P1=0), "severity_counts differs"),
        (lambda p: p["current_applicability"].update(current_five_fold_design_calendar_feasible=True), "current_applicability differs"),
        (lambda p: p["verdict"].update(v5_kernel_accepted_as_synthetic_executor_foundation=True), "verdict differs"),
        (lambda p: p["verdict"].update(v5_preregistration_accepted_for_inference_work=True), "verdict differs"),
        (lambda p: p["preserved_authority"].update(complete_tournament_power_simulation_authorized=True), "preserved_authority differs"),
        (lambda p: p["preserved_authority"].update(source_or_outcome_value_access_authorized=True), "preserved_authority differs"),
        (lambda p: p["preserved_authority"].update(trades_authorized=0), "preserved_authority differs"),
    ],
)
def test_review_cannot_be_weakened_after_canonical_rebind(monkeypatch: pytest.MonkeyPatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_strategic_tournament_v5_review(payload, verify_bound_files=False)


def test_unrebound_authority_mutation_fails_at_canonical_boundary() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content differs"):
        review.validate_strategic_tournament_v5_review(payload)


def test_review_path_and_content_are_ascii() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v5-independent-review-2026-08-08.json"
