from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.fund_policy.measurement_config import (
    REQUIRED_COST_COMPONENTS,
    REQUIRED_SLEEVES,
    assess_measurement_profile,
    load_measurement_profile,
    measurement_profile_from_payload,
    validate_measurement_profile,
)


pytestmark = pytest.mark.unit


def _owner():
    return SimpleNamespace(
        profile_id="pilot_project_owner_personal_fund",
        objective_currency="EUR",
        tax_residence_country_code="NL",
    )


def test_pilot_contract_is_structurally_valid_but_decision_incomplete():
    profile = load_measurement_profile()
    assessment = assess_measurement_profile(profile, _owner())

    assert profile.policy_currency == "EUR"
    assert profile.payload["measurement_architecture"]["measurement_basis"] == "exact_investable_instruments"
    assert profile.payload["measurement_architecture"]["primary_market_data_route"] == "existing_licensed_neon_exact_instrument_data"
    assert profile.payload["measurement_architecture"]["ibkr_route_role"] == "optional_validation_and_gap_fill"
    assert {item["id"] for item in profile.payload["policy_benchmarks"]} == REQUIRED_SLEEVES
    assert {item["id"] for item in profile.payload["cost_model"]["components"]} == REQUIRED_COST_COMPONENTS
    assert assessment["status"] == "fail"
    assert "cash_hurdle_history_chain_incomplete" in assessment["blockers"]
    assert "policy_benchmark_not_accepted:inflation_linked_bonds" in assessment["blockers"]
    assert "research_alignment_acceptance_evidence_invalid" not in assessment["blockers"]
    assert assessment["evidence"]["capital_deployment_authorized"] is False


def test_contract_rejects_price_only_or_incomplete_component_sets():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["policy_benchmarks"][0]["total_return"] = False
    payload["cost_model"]["components"].pop()

    issues = validate_measurement_profile(payload)

    assert "benchmark_total_return_required:global_equity" in issues
    assert "cost_components_must_match_required_set" in issues


def test_contract_requires_policy_currency_and_complete_hedge_formula():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["policy_benchmarks"][0]["currency"] = "USD"
    payload["return_policy"]["currency_translation"]["fully_hedged_return_formula"] = "trust me"

    issues = validate_measurement_profile(payload)

    assert "benchmark_currency_must_match_policy_currency:global_equity" in issues
    assert "invalid_fully_hedged_return_formula" in issues


def test_research_fx_acceptance_is_hash_bound():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["return_policy"]["currency_translation"]["research_alignment_acceptance_sha256"] = "0" * 64
    profile = measurement_profile_from_payload(payload)

    assert "research_alignment_acceptance_evidence_invalid" in assess_measurement_profile(
        profile, _owner()
    )["blockers"]


def test_owner_currency_and_tax_binding_fail_closed():
    profile = load_measurement_profile()
    owner = SimpleNamespace(
        profile_id="another_owner",
        objective_currency="USD",
        tax_residence_country_code="DE",
    )

    blockers = assess_measurement_profile(profile, owner)["blockers"]

    assert "measurement_contract_owner_profile_mismatch" in blockers
    assert "measurement_contract_policy_currency_mismatch" in blockers
    assert "measurement_contract_tax_residence_mismatch" in blockers


def test_accepted_status_cannot_promote_placeholder_series_or_missing_evidence():
    payload = copy.deepcopy(load_measurement_profile().payload)
    for benchmark in payload["policy_benchmarks"]:
        benchmark["decision_status"] = "accepted"
        benchmark["data_access_status"] = "confirmed"
    payload["hurdles"]["cash"]["history_chain_status"] = "complete"
    payload["tax_measurement"]["specialist_confirmation_status"] = "confirmed"
    payload["acceptance"].update({
        "data_access_confirmed": True,
        "owner_accepted": True,
        "independent_review_passed": True,
    })

    blockers = assess_measurement_profile(measurement_profile_from_payload(payload), _owner())["blockers"]

    assert "policy_benchmark_placeholder_prohibited:nominal_government_bonds" not in blockers
    assert "policy_benchmark_placeholder_prohibited:managed_futures" in blockers
    assert "tax_measurement_authenticated_specialist_evidence_validation_required" in blockers
    assert "measurement_contract_owner_acceptance_reference_required" in blockers


def test_structural_loader_allows_unresolved_decisions_but_not_malformed_statuses():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["policy_benchmarks"][0]["decision_status"] = "silently_defaulted"

    with pytest.raises(ValueError, match="invalid_benchmark_decision_status"):
        measurement_profile_from_payload(payload)


def test_contract_rejects_transferable_or_committed_ibkr_market_data():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["measurement_architecture"]["ibkr_entitlement_scope"] = "shared_service"
    payload["measurement_architecture"]["raw_ibkr_market_data_committed"] = True

    issues = validate_measurement_profile(payload)

    assert "invalid_ibkr_entitlement_scope" in issues
    assert "raw_ibkr_market_data_must_not_be_committed" in issues


def test_contract_rejects_ibkr_first_or_subscription_without_owner_gate():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["measurement_architecture"]["source_priority"].reverse()
    payload["measurement_architecture"]["primary_market_data_route"] = "ibkr_tws_api_adjusted_last"
    payload["measurement_architecture"]["new_subscription_requires_separate_owner_approval"] = False

    issues = validate_measurement_profile(payload)

    assert "invalid_measurement_source_priority" in issues
    assert "invalid_primary_market_data_route" in issues
    assert "new_subscription_owner_approval_required" in issues


def test_contract_runtime_recomputes_official_issuer_evidence_hash():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["measurement_architecture"]["official_issuer_history_sha256"] = "0" * 64

    assessment = assess_measurement_profile(measurement_profile_from_payload(payload), _owner())

    assert "measurement_contract_official_issuer_history_evidence_invalid" in assessment["blockers"]
    assert assessment["evidence"]["official_issuer_history_evidence_hash_valid"] is False
