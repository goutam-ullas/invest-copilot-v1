from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_coverage_expansion_v4_review as review


def payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def rebound_rejection(monkeypatch: pytest.MonkeyPatch, mutate, message: str) -> None:
    candidate = copy.deepcopy(payload())
    mutate(candidate)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(candidate))
    with pytest.raises(ValueError, match=message):
        review.validate_cross_country_coverage_expansion_v4_review(candidate)


def test_repository_review_rejects_v4_and_preserves_175_keys() -> None:
    assert review.load_and_validate_cross_country_coverage_expansion_v4_review() == {
        "valid": True,
        "classification": "additive_independent_review",
        "reviewed_candidate": "rejected_as_accepted_unpopulated_requirements_foundation",
        "reviewed_v4_preserved": True,
        "deterministic_expected_keys": 175,
        "findings": 7,
        "external_access_performed": False,
        "metadata_population_authorized": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_v4_package_and_upstream() -> None:
    assert set(review.EXPECTED_BINDINGS) == {
        "reviewed_v4_json", "reviewed_v4_validator", "reviewed_v4_tests",
        "v3_independent_review", "pit_v7_independent_review", "fold_v3_independent_review",
        "pit_v8_candidate", "fold_v4_candidate",
    }
    for path_text, digest, _role in review.EXPECTED_BINDINGS.values():
        assert hashlib.sha256((review.REPO_ROOT / path_text).read_bytes()).hexdigest() == digest


def test_plain_mutation_fails_canonical_binding() -> None:
    candidate = payload()
    candidate["verdict"]["accepted_as_unpopulated_requirements_foundation"] = True
    with pytest.raises(ValueError, match="differs from frozen content"):
        review.validate_cross_country_coverage_expansion_v4_review(candidate)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (lambda p: p["bindings"]["reviewed_v4_json"].update(role="accepted_foundation"), "binding reviewed_v4_json differs"),
        (lambda p: p["review_boundary"].update(web_or_external_access_performed=True), "review boundary differs"),
        (lambda p: p["review_boundary"].update(provider_or_series_values_accessed=0), "review boundary differs"),
        (lambda p: p["verdict"].update(accepted_as_unpopulated_requirements_foundation=True), "verdict semantics differ"),
        (lambda p: p["verdict"].update(accepted_as_coverage_evidence=True), "verdict semantics differ"),
        (lambda p: p["verdict"].update(deterministic_175_key_expansion_accepted=False), "verdict semantics differ"),
        (lambda p: p["verdict"].update(metadata_population_may_start=True), "verdict semantics differ"),
        (lambda p: p["preserved_strengths"].update(expected_key_count=174), "preserved_strengths semantics differ"),
        (lambda p: p["preserved_strengths"].update(empty_coverage_complete=True), "preserved_strengths semantics differ"),
        (lambda p: p["ranked_findings"][0].update(severity="P3"), "ranked_findings semantics differ"),
        (lambda p: p["ranked_findings"][0].update(required_remediation="trust_the_caller"), "ranked_findings semantics differ"),
        (lambda p: p["ranked_findings"].pop(), "ranked_findings semantics differ"),
        (lambda p: p["observed_adversarial_evidence"].update(forged_full_population_reported_complete=False), "observed_adversarial_evidence semantics differ"),
        (lambda p: p["observed_adversarial_evidence"].update(forged_full_population_unresolved_key_count=1), "observed_adversarial_evidence semantics differ"),
        (lambda p: p["observed_adversarial_evidence"].update(post_evidence_material_cell_mutation_remained_complete=False), "observed_adversarial_evidence semantics differ"),
        (lambda p: p["required_successor_contract"].update(process_owned_non_caller_constructible_evidence_resolver=False), "required_successor_contract semantics differ"),
        (lambda p: p["required_successor_contract"].pop("canonical_full_cell_and_evidence_graph_binding"), "required_successor_contract semantics differ"),
        (lambda p: p["required_successor_contract"].update(canonical_hash_alone_sufficient=True), "required_successor_contract semantics differ"),
        (lambda p: p["completion_sequence"].__setitem__(0, "accept_v4"), "completion_sequence semantics differ"),
        (lambda p: p["completion_sequence"].pop(), "completion_sequence semantics differ"),
        (lambda p: p["authority"].update(metadata_population_authorized=True), "authority semantics differ"),
        (lambda p: p["authority"].update(series_value_fetch_authorized=True), "authority semantics differ"),
        (lambda p: p["authority"].update(trades_authorized=0), "authority semantics differ"),
    ],
)
def test_hash_rebinding_cannot_weaken_review_semantics(monkeypatch, mutate, message) -> None:
    rebound_rejection(monkeypatch, mutate, message)


def test_review_encodes_every_requested_rejection_dimension() -> None:
    titles = {finding["title"] for finding in payload()["ranked_findings"]}
    assert titles == {
        "self_authenticating_registries_allow_forged_full_completion",
        "evidence_is_not_bound_to_the_full_populated_cell",
        "legal_and_license_evidence_is_not_authenticated_or_semantically_validated",
        "compatibility_evidence_does_not_prove_cross_source_compatibility",
        "independent_review_and_gap_resolution_are_caller_forgeable",
        "reviewed_v4_package_is_not_hash_closed_by_its_contract",
        "pending_feature_and_fold_bindings_are_not_acceptance_authority",
    }


def test_preserved_arithmetic_and_empty_state_are_exact() -> None:
    strengths = payload()["preserved_strengths"]
    parts = (
        "predictor_key_count", "country_local_outcome_key_count",
        "global_outcome_key_count", "owner_bridge_key_count",
    )
    assert sum(strengths[key] for key in parts) == strengths["expected_key_count"] == 175
    assert strengths["empty_population_count"] == 0
    assert strengths["empty_missing_key_count"] == 175
    assert strengths["empty_coverage_complete"] is False


def test_no_access_and_all_authorities_remain_closed() -> None:
    candidate = payload()
    assert all(value is False for value in candidate["authority"].values())
    boundary = candidate["review_boundary"]
    assert boundary["synthetic_payloads_only"] is True
    assert boundary["web_or_external_access_performed"] is False
    assert boundary["provider_metadata_or_endpoints_accessed"] is False
    assert boundary["provider_or_series_values_accessed"] is False
    assert boundary["private_database_queried"] is False
    assert boundary["predictor_or_outcome_values_accessed"] is False
