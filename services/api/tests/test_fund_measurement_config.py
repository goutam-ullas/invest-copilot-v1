from __future__ import annotations

import copy
import hashlib
import json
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
from app.fund_policy import measurement_config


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
    payload["tax_measurement"]["research_measurement_status"] = "pending"
    payload["tax_measurement"]["confirmation_basis"] = "specialist_evidence_pending"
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


def test_owner_accepted_provisional_tax_measurement_is_hash_bound_and_not_advice():
    profile = load_measurement_profile()
    assessment = assess_measurement_profile(profile, _owner())

    assert assessment["evidence"]["tax_research_measurement_status"] == "owner_accepted_provisional"
    assert assessment["evidence"]["tax_owner_acceptance_hash_valid"] is True
    assert assessment["evidence"]["tax_specialist_confirmation_status"] == "pending"
    assert assessment["evidence"]["tax_vehicle_admission_authorized"] is False
    assert "tax_measurement_owner_acceptance_pending" not in assessment["blockers"]
    assert "tax_measurement_specialist_confirmation_pending" in assessment["blockers"]
    assert "tax_measurement_authenticated_specialist_evidence_validation_required" in assessment["blockers"]


def test_provisional_tax_measurement_rejects_wrong_owner_acceptance_hash():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["tax_measurement"]["owner_acceptance_sha256"] = "0" * 64

    assessment = assess_measurement_profile(
        measurement_profile_from_payload(payload), _owner()
    )

    assert "tax_measurement_owner_acceptance_evidence_invalid" in assessment["blockers"]


@pytest.mark.parametrize(
    ("field", "value", "expected_issue"),
    [
        (
            "specialist_confirmation_status",
            "confirmed",
            "provisional_tax_measurement_requires_pending_specialist_status",
        ),
        (
            "confirmation_basis",
            "specialist_evidence_pending",
            "provisional_tax_measurement_confirmation_basis_invalid",
        ),
        ("specialist_advice_claimed", True, "tax_specialist_advice_claim_must_be_false"),
        ("vehicle_admission_authorized", True, "tax_measurement_cannot_authorize_vehicle_admission"),
        ("annual_refresh_required", False, "provisional_tax_measurement_annual_refresh_required"),
    ],
)
def test_provisional_tax_measurement_rejects_contradictory_statuses(
    field, value, expected_issue
):
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["tax_measurement"][field] = value

    assert expected_issue in validate_measurement_profile(payload)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("accepted_scope", "after_tax_candidate_ranking", True),
        ("preserved_limitations", "future_tax_year_assumptions_frozen", True),
        ("preserved_limitations", "owner_profile_reuse_authorized", True),
        ("controls", "specialist_confirmation_status", "confirmed"),
        ("controls", "measurement_profile_reference_update_authorized", False),
        ("refresh_policy", "annual_refresh_required", False),
        ("refresh_policy", "annual_refresh_required", "__delete__"),
        ("refresh_policy", "unexpected_refresh", True),
        ("refresh_policy", "", "__empty_section__"),
    ],
)
def test_tax_acceptance_scope_cannot_be_widened_with_a_rehashed_artifact(
    tmp_path, monkeypatch, section, field, value
):
    payload = copy.deepcopy(load_measurement_profile().payload)
    acceptance_source = measurement_config._REPO_ROOT / payload["tax_measurement"][
        "owner_acceptance_reference"
    ]
    acceptance = json.loads(acceptance_source.read_text(encoding="utf-8"))
    evidence_source = measurement_config._REPO_ROOT / acceptance[
        "accepted_measurement_evidence"
    ]["reference"]
    evidence_path = tmp_path / "tax-reserve.json"
    evidence_path.write_bytes(evidence_source.read_bytes())
    acceptance["accepted_measurement_evidence"]["reference"] = "tax-reserve.json"
    if value == "__empty_section__":
        acceptance[section] = {}
    elif value == "__delete__":
        acceptance[section].pop(field)
    else:
        acceptance[section][field] = value
    acceptance_path = tmp_path / "acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
    payload["tax_measurement"]["owner_acceptance_reference"] = "acceptance.json"
    payload["tax_measurement"]["owner_acceptance_sha256"] = hashlib.sha256(
        acceptance_path.read_bytes()
    ).hexdigest()
    monkeypatch.setattr(measurement_config, "_REPO_ROOT", tmp_path)

    assessment = assess_measurement_profile(
        measurement_profile_from_payload(payload), _owner()
    )

    assert "tax_measurement_owner_acceptance_evidence_invalid" in assessment["blockers"]
    assert "tax_measurement_specialist_confirmation_pending" in assessment["blockers"]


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
