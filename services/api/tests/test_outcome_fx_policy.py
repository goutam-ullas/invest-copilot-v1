"""Adversarial tests for the results-blind Stage 3 outcome FX proposal."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy.outcome_fx_policy import (
    DEFAULT_POLICY_PATH,
    EXPECTED_POLICY_CANONICAL_SHA256,
    EXPECTED_POLICY_FILE_SHA256,
    FRED_MANIFEST_HASH,
    canonical_hash,
    validate_outcome_fx_policy,
)


def _policy():
    return json.loads(DEFAULT_POLICY_PATH.read_text(encoding="utf-8"))


def test_repository_proposal_validates_results_blind_and_pending():
    result = validate_outcome_fx_policy(_policy())
    assert result == {
        "valid": True,
        "results_blind": True,
        "issuer_source_count": 6,
        "translated_sleeves": ["global_equity", "gold"],
        "recommended_route": "fixed_reference_h10_noon_new_york_exact_calendar_date",
        "owner_decision": "pending",
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
        "content_hash": EXPECTED_POLICY_CANONICAL_SHA256,
    }


def test_policy_file_and_canonical_hashes_are_exact():
    assert hashlib.sha256(DEFAULT_POLICY_PATH.read_bytes()).hexdigest() == EXPECTED_POLICY_FILE_SHA256
    assert canonical_hash(_policy()) == EXPECTED_POLICY_CANONICAL_SHA256


def test_exact_six_issuer_sources_and_currency_scope_are_bound():
    issuers = _policy()["issuer_scope"]
    assert len(issuers) == 6
    assert {item["sleeve"] for item in issuers} == {
        "cash", "broad_commodities", "global_equity", "gold",
        "inflation_linked_bonds", "nominal_government_bonds",
    }
    assert {
        item["sleeve"] for item in issuers if item["fx_translation_required"]
    } == {"global_equity", "gold"}
    assert all(
        item["currency"] == ("USD" if item["fx_translation_required"] else "EUR")
        for item in issuers
    )
    assert all(len(item["normalized_sha256"]) == 64 for item in issuers)
    assert all(len(item["lineage_sha256"]) == 64 for item in issuers)


def test_route_comparison_recommends_explicit_fixed_reference_without_false_precision():
    policy = _policy()
    exact_timestamp, fixed_reference = policy["route_comparison"]
    assert exact_timestamp["currently_executable_results_blind"] is False
    assert exact_timestamp["status"] == "blocked_missing_issuer_NAV_timestamp_evidence"
    assert fixed_reference["currently_executable_results_blind"] is True
    assert policy["recommendation"]["route_id"] == fixed_reference["route_id"]
    deterministic = policy["deterministic_policy"]
    assert "not_claimed_to_match" in deterministic["timestamp_interpretation"]
    assert deterministic["fx_source"]["manifest_hash"] == FRED_MANIFEST_HASH
    assert deterministic["calendar_date_tolerance_days"] == 0
    assert all(
        deterministic[field] is False
        for field in (
            "carry_forward_permitted", "backfill_permitted", "interpolation_permitted",
            "nearest_fixing_substitution_permitted", "one_sleeve_fallback_permitted",
        )
    )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["recommendation"].update(
            route_id="exact_issuer_nav_timestamp_binding"
        ),
        lambda value: value["deterministic_policy"].update(carry_forward_permitted=True),
        lambda value: value["deterministic_policy"].update(calendar_date_tolerance_days=1),
        lambda value: value["deterministic_policy"]["fx_source"].update(
            manifest_hash="0" * 64
        ),
        lambda value: value["fallback_and_abstention"].update(
            missing_exact_date_DEXUSEU="use_prior_business_day"
        ),
        lambda value: value["owner_decision"].update(status="accepted"),
        lambda value: value["authority"].update(calibration_authorized=True),
        lambda value: value["results_blind_attestation"].update(outcome_values_read=True),
    ],
)
def test_policy_authority_route_fallback_and_lineage_mutations_fail(mutation):
    policy = _policy()
    mutation(policy)
    with pytest.raises(ValueError):
        validate_outcome_fx_policy(policy, verify_repository_bindings=False)


def test_issuer_substitution_removal_and_currency_relabelling_fail():
    policy = _policy()
    policy["issuer_scope"].pop()
    with pytest.raises(ValueError):
        validate_outcome_fx_policy(policy, verify_repository_bindings=False)

    policy = _policy()
    policy["issuer_scope"][0] = copy.deepcopy(policy["issuer_scope"][1])
    with pytest.raises(ValueError):
        validate_outcome_fx_policy(policy, verify_repository_bindings=False)

    policy = _policy()
    next(item for item in policy["issuer_scope"] if item["sleeve"] == "gold")[
        "currency"
    ] = "EUR"
    with pytest.raises(ValueError):
        validate_outcome_fx_policy(policy, verify_repository_bindings=False)


@pytest.mark.parametrize("field", ["results", "outcomes", "return_values", "scenario_outcomes"])
def test_observation_outcome_and_result_payload_smuggling_fails(field):
    policy = _policy()
    policy["recommendation"][field] = []
    with pytest.raises(ValueError, match="outcome or result payload"):
        validate_outcome_fx_policy(policy, verify_repository_bindings=False)


def test_repository_binding_is_fail_closed_without_reading_private_sources(tmp_path):
    with pytest.raises(ValueError, match="repository binding is missing or changed"):
        validate_outcome_fx_policy(_policy(), repo_root=tmp_path)
