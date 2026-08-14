from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import pytest

from app.fund_policy.factor_role_disposition import (
    AUTHORITY,
    OWNER_OPTIONS,
    PROPOSAL_CONTENT_HASH,
    PROPOSAL_FILE_SHA256,
    PROPOSAL_PATH,
    PROPOSAL_STATUS,
    REPOSITORY_BINDINGS,
    canonical_hash,
    validate_factor_role_disposition,
    validate_repository_bindings,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
PROPOSAL = REPO_ROOT / PROPOSAL_PATH


def _proposal() -> dict:
    return json.loads(PROPOSAL.read_text(encoding="utf-8"))


def test_exact_proposal_file_content_hash_and_validation() -> None:
    raw = PROPOSAL.read_bytes()
    payload = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() == PROPOSAL_FILE_SHA256
    assert canonical_hash(payload) == PROPOSAL_CONTENT_HASH
    assert validate_factor_role_disposition(payload) == {
        "valid": True,
        "proposal_version": "stage3-factor-role-disposition:v1",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "content_hash": PROPOSAL_CONTENT_HASH,
        "status": PROPOSAL_STATUS,
        "owner_decision_pending": True,
        "existing_contracts_modified": False,
        "calibration_authorized": False,
        "factor_admission_authorized": False,
        "capital_deployment_authorized": False,
    }


def test_all_current_fiscal_liquidity_and_governance_bindings_are_exact() -> None:
    payload = _proposal()
    assert payload["repository_bindings"] == REPOSITORY_BINDINGS
    validate_repository_bindings()
    for binding in REPOSITORY_BINDINGS.values():
        assert hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding[
            "file_sha256"
        ]


def test_existing_binding_preregistration_and_status_are_preserved() -> None:
    preservation = _proposal()["current_contract_preservation"]
    assert preservation == {
        "existing_factor_binding_modified": False,
        "existing_preregistration_modified": False,
        "existing_status_modified": False,
        "current_factor_count": 11,
        "current_admissible_factor_count": 0,
        "current_blocked_factor_count": 11,
        "current_calibration_input_emitted": False,
        "proposal_is_successor_design_input_only": True,
    }


def test_two_track_roles_encode_structural_availability_without_authority() -> None:
    payload = _proposal()
    findings = payload["availability_findings"]
    assert findings["fiscal_stress_v2"][
        "first_episode_eligibility_no_earlier_than_approximately"
    ] == "2035-11"
    assert findings["market_liquidity_v1"]["usable_prebreak_two_leg_composite_exists"] is False
    assert findings["market_liquidity_v1"][
        "first_episode_eligibility_no_earlier_than_approximately"
    ] == "2045-12"
    assert findings["technology_relative_equity"] == {
        "two_leg_arithmetic_implemented": True,
        "market_input_lineage_resolved": False,
        "current_calibration_eligible": False,
    }
    assert findings["provisional_proxies"]["count"] == 8
    assert findings["provisional_proxies"]["final_reassessment_mandatory"] is True
    assert findings["provisional_proxies"]["silent_carry_forward_permitted"] is False
    assert findings["managed_futures"] == {
        "status": "paper_only",
        "deployable_weight": 0,
        "candidate_admission_granted": False,
    }

    tracks = payload["recommended_two_track_architecture"]
    assert tracks["subject_to_explicit_owner_acceptance"] is True
    assert tracks["track_1_deployable_core_calibration"]["principle"] == (
        "deployable_core_calibration_must_not_be_blocked_by_structurally_unavailable_factors"
    )
    monitor = tracks["track_2_forward_regime_monitoring"]
    assert monitor["fiscal_stress_v2_role"] == "forward_regime_monitor_and_paper_research"
    assert monitor["market_liquidity_v1_role"] == "prospective_paper_only_research"
    assert monitor["risk_flag_use_currently_permitted"] is False
    assert monitor["silent_risk_flag_promotion_permitted"] is False


def test_fiscal_and_liquidity_cannot_enter_current_calibration_magnitudes_weights_or_admission() -> None:
    payload = _proposal()
    core = payload["recommended_two_track_architecture"]["track_1_deployable_core_calibration"]
    assert core["fiscal_stress_in_historical_joint_vector"] is False
    assert core["market_liquidity_in_historical_joint_vector"] is False
    assert core["scenario_magnitudes_produced_by_this_proposal"] is False
    assert core["weights_produced_by_this_proposal"] is False
    assert core["factor_admissions_produced_by_this_proposal"] is False
    prohibited = set(payload["prohibited_uses_under_current_contracts"])
    assert {
        "fiscal_stress_in_historical_joint_calibration",
        "market_liquidity_in_historical_joint_calibration",
        "fiscal_stress_or_market_liquidity_in_scenario_magnitudes",
        "fiscal_stress_or_market_liquidity_in_portfolio_weights",
        "fiscal_stress_or_market_liquidity_in_factor_admissions",
        "silent_risk_flag_or_veto_promotion",
        "empirical_outcome_inspection_or_encoding",
    } == prohibited


def test_all_four_unsafe_alternatives_are_explicitly_rejected() -> None:
    alternatives = [item["alternative"] for item in _proposal()["alternatives_rejected"]]
    assert alternatives == [
        "silently_shorten_120_month_windows",
        "bridge_the_November_2025_market_liquidity_break",
        "impute_missing_factors",
        "allow_unavailable_dimensions_to_veto_core_deployment_indefinitely",
    ]


def test_owner_decision_is_exactly_binary_pending_and_not_inferred() -> None:
    decision = _proposal()["owner_decision_required"]
    assert decision["decision_status"] == "pending"
    assert decision["options"] == OWNER_OPTIONS
    assert decision["selected_option_id"] is None
    assert decision["owner_acceptance_recorded"] is False
    assert decision["selection_by_inference_permitted"] is False


def test_all_authority_and_results_controls_remain_false() -> None:
    payload = _proposal()
    assert payload["authority"] == AUTHORITY
    assert not any(payload["authority"].values())
    assert not any(payload["no_results_controls"].values())


@pytest.mark.parametrize(
    "mutator",
    [
        lambda p: p.__setitem__("status", "owner_accepted"),
        lambda p: p["owner_decision_required"].__setitem__("selected_option_id", "accept_role_reclassification"),
        lambda p: p["owner_decision_required"].__setitem__("owner_acceptance_recorded", True),
        lambda p: p["current_contract_preservation"].__setitem__("existing_preregistration_modified", True),
        lambda p: p["availability_findings"]["fiscal_stress_v2"].__setitem__(
            "first_episode_eligibility_no_earlier_than_approximately", "2025-11"
        ),
        lambda p: p["availability_findings"]["market_liquidity_v1"].__setitem__(
            "usable_prebreak_two_leg_composite_exists", True
        ),
        lambda p: p["availability_findings"]["provisional_proxies"].__setitem__("count", True),
        lambda p: p["availability_findings"]["managed_futures"].__setitem__("deployable_weight", False),
        lambda p: p["recommended_two_track_architecture"]["track_2_forward_regime_monitoring"].__setitem__(
            "risk_flag_use_currently_permitted", True
        ),
        lambda p: p["authority"].__setitem__("calibration_authorized", True),
        lambda p: p["no_results_controls"].__setitem__("empirical_outcomes_inspected", True),
        lambda p: p.__setitem__("empirical_results", [1.0]),
    ],
)
def test_any_role_authority_outcome_or_contract_mutation_fails(mutator) -> None:
    payload = copy.deepcopy(_proposal())
    mutator(payload)
    with pytest.raises(ValueError):
        validate_factor_role_disposition(payload, verify_repository_artifacts=False)


def test_non_finite_metadata_fails_before_hash_comparison() -> None:
    payload = copy.deepcopy(_proposal())
    payload["availability_findings"]["provisional_proxies"]["count"] = math.nan
    with pytest.raises(ValueError, match="non-finite"):
        validate_factor_role_disposition(payload, verify_repository_artifacts=False)
