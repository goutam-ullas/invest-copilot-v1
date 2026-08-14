"""Adversarial tests for the Stage 3 factor-role owner acceptance."""

from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy.factor_role_acceptance import (
    DEFAULT_ACCEPTANCE_PATH,
    validate_factor_role_acceptance,
)


def _record():
    return json.loads(DEFAULT_ACCEPTANCE_PATH.read_text(encoding="utf-8"))


def test_repository_acceptance_is_exact_and_design_only():
    result = validate_factor_role_acceptance(_record())
    assert result["valid"] is True
    assert result["selected_option"] == "accept_role_reclassification"
    assert result["successor_design_authorized"] is True
    assert result["calibration_run_authorized"] is False
    assert result["capital_deployment_authorized"] is False


@pytest.mark.parametrize("field", [
    "historical_outcome_inspection_authorized", "calibration_run_authorized",
    "factor_admission_authorized", "scenario_magnitude_authorized", "portfolio_weight_authorized",
    "capital_deployment_authorized", "orders_authorized", "trades_authorized",
])
def test_acceptance_cannot_promote_authority(field):
    payload = _record()
    payload["authority"][field] = True
    with pytest.raises(ValueError, match="authority exceeds"):
        validate_factor_role_acceptance(payload)


def test_owner_text_and_evidence_bindings_are_exact():
    payload = _record()
    payload["owner_decision_source"]["verbatim_response"] += "."
    with pytest.raises(ValueError, match="owner acceptance source"):
        validate_factor_role_acceptance(payload)
    payload = _record()
    payload["accepted_proposal_review"]["file_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="review binding"):
        validate_factor_role_acceptance(payload)


@pytest.mark.parametrize("field", [
    "exact_successor_factor_binding_required", "results_blind_preregistration_v3_required",
    "point_in_time_lineage_required_for_every_core_factor", "historical_market_outcome_lineage_required",
    "sample_and_episode_gates_required", "eight_proxy_final_reassessment_required",
    "independent_review_required", "future_factor_admission_requires_explicit_owner_acceptance",
    "managed_futures_remains_paper_only_zero_weight",
])
def test_preserved_gates_cannot_be_weakened(field):
    payload = _record()
    payload["preserved_gates"][field] = False
    with pytest.raises(ValueError, match="gate was weakened"):
        validate_factor_role_acceptance(payload)


def test_unknown_fields_fail_closed():
    payload = copy.deepcopy(_record())
    payload["calibration_results"] = []
    with pytest.raises(ValueError, match="fields differ"):
        validate_factor_role_acceptance(payload)
