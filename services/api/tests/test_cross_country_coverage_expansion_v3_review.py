from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_coverage_expansion_v3_review as review


def payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def rebound_rejection(monkeypatch: pytest.MonkeyPatch, mutate, message: str) -> None:
    candidate = copy.deepcopy(payload())
    mutate(candidate)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(candidate))
    with pytest.raises(ValueError, match=message):
        review.validate_cross_country_coverage_expansion_v3_review(candidate)


def test_repository_review_rejects_v3_and_preserves_175_keys() -> None:
    assert review.load_and_validate_cross_country_coverage_expansion_v3_review() == {
        "valid": True,
        "classification": "additive_independent_review",
        "reviewed_candidate": "rejected_as_unpopulated_requirements_and_expansion_foundation",
        "reviewed_v3_preserved": True,
        "deterministic_expected_keys": 175,
        "findings": 7,
        "external_access_performed": False,
        "metadata_population_authorized": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_v3_files_and_methodology_chain() -> None:
    assert set(review.EXPECTED_BINDINGS) == {
        "reviewed_v3_json", "reviewed_v3_validator", "reviewed_v3_tests",
        "grid_v2_review", "provider_shortlist_review", "pit_v6_review", "fold_v2_review",
        "pit_v7_candidate", "pit_v7_implementation", "pit_v7_tests",
        "fold_v3_candidate", "fold_v3_implementation", "fold_v3_tests",
    }
    for path_text, digest, _role in review.EXPECTED_BINDINGS.values():
        assert hashlib.sha256((review.REPO_ROOT / path_text).read_bytes()).hexdigest() == digest


def test_reviewed_v3_files_are_preserved_by_exact_hash() -> None:
    expected = {
        "reviewed_v3_json": "38c7f2b98cc46ac3f838a278ae7e522950d7f735a4e9fd133dcb9c8d9e21fb9f",
        "reviewed_v3_validator": "78f3df35d73c837d859c30f1a157ec97454f33db4329d1b906bb37178a471f8a",
        "reviewed_v3_tests": "17e3d0c383a0dae5180b318527d472ac87c890c1ce24d4059d834f452d1cf685",
    }
    for name, digest in expected.items():
        assert hashlib.sha256((review.REPO_ROOT / review.EXPECTED_BINDINGS[name][0]).read_bytes()).hexdigest() == digest


def test_plain_mutation_fails_canonical_binding() -> None:
    candidate = payload()
    candidate["verdict"]["accepted_as_unpopulated_requirements_and_expansion_foundation"] = True
    with pytest.raises(ValueError, match="differs from frozen content"):
        review.validate_cross_country_coverage_expansion_v3_review(candidate)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (lambda p: p["bindings"]["reviewed_v3_json"].update(role="accepted_foundation"), "binding reviewed_v3_json differs"),
        (lambda p: p["review_boundary"].update(web_or_external_access_performed=True), "review boundary differs"),
        (lambda p: p["review_boundary"].update(provider_or_series_values_accessed=0), "review boundary differs"),
        (lambda p: p["verdict"].update(accepted_as_unpopulated_requirements_and_expansion_foundation=True), "verdict semantics differ"),
        (lambda p: p["verdict"].update(deterministic_175_key_expansion_accepted=False), "verdict semantics differ"),
        (lambda p: p["verdict"].update(metadata_population_may_start=True), "verdict semantics differ"),
        (lambda p: p["preserved_strengths"].update(expected_key_count=174), "preserved_strengths semantics differ"),
        (lambda p: p["preserved_strengths"].update(global_process_replication_as_independent_country_rows_prohibited=False), "preserved_strengths semantics differ"),
        (lambda p: p["ranked_findings"][0].update(severity="P3"), "ranked_findings semantics differ"),
        (lambda p: p["ranked_findings"][0].update(required_remediation="accept_bogus_evidence"), "ranked_findings semantics differ"),
        (lambda p: p["ranked_findings"].pop(), "ranked_findings semantics differ"),
        (lambda p: p["observed_adversarial_evidence"].update(bogus_175_cell_grid_reported_complete=False), "observed_adversarial_evidence semantics differ"),
        (lambda p: p["observed_adversarial_evidence"].update(bogus_grid_unresolved_key_count=1), "observed_adversarial_evidence semantics differ"),
        (lambda p: p["observed_adversarial_evidence"]["accepted_rebound_mutations"].pop(), "observed_adversarial_evidence semantics differ"),
        (lambda p: p["required_successor_contract"].update(authenticated_vintage_license_compatibility_and_review_evidence=False), "required_successor_contract semantics differ"),
        (lambda p: p["required_successor_contract"].pop("exact_nested_scope_and_succession_semantics"), "required_successor_contract semantics differ"),
        (lambda p: p["required_successor_contract"].update(canonical_hash_alone_sufficient=True), "required_successor_contract semantics differ"),
        (lambda p: p["completion_sequence"].__setitem__(0, "accept_v3"), "completion_sequence semantics differ"),
        (lambda p: p["completion_sequence"].pop(), "completion_sequence semantics differ"),
        (lambda p: p["authority"].update(metadata_population_authorized=True), "authority semantics differ"),
        (lambda p: p["authority"].update(series_value_fetch_authorized=True), "authority semantics differ"),
        (lambda p: p["authority"].update(trades_authorized=0), "authority semantics differ"),
    ],
)
def test_hash_rebinding_cannot_weaken_review_semantics(monkeypatch, mutate, message) -> None:
    rebound_rejection(monkeypatch, mutate, message)


def test_review_encodes_every_requested_rejection_dimension() -> None:
    candidate = payload()
    assert {finding["title"] for finding in candidate["ranked_findings"]} == {
        "bogus_evidence_can_complete_the_grid",
        "populated_cell_schema_cannot_represent_declared_contracts",
        "succession_and_scope_semantics_are_not_enforced",
        "topology_synchronization_and_catalog_semantics_can_diverge",
        "gap_resolution_evidence_is_unauthenticated",
        "scope_and_candidate_multiplicity_lack_frozen_rationale",
        "methodology_bindings_are_stale",
    }
    assert candidate["verdict"]["deterministic_175_key_expansion_accepted"] is True
    assert candidate["verdict"]["populated_completion_logic_accepted"] is False


def test_preserved_arithmetic_is_exact() -> None:
    strengths = payload()["preserved_strengths"]
    assert strengths["predictor_key_count"] == 120
    assert strengths["country_local_outcome_key_count"] == 40
    assert strengths["global_outcome_key_count"] == 3
    assert strengths["owner_bridge_key_count"] == 12
    assert sum(strengths[key] for key in (
        "predictor_key_count", "country_local_outcome_key_count",
        "global_outcome_key_count", "owner_bridge_key_count",
    )) == strengths["expected_key_count"] == 175


def test_no_access_and_all_authorities_remain_closed() -> None:
    candidate = payload()
    assert all(value is False for value in candidate["authority"].values())
    boundary = candidate["review_boundary"]
    assert boundary["web_or_external_access_performed"] is False
    assert boundary["provider_metadata_or_endpoints_accessed"] is False
    assert boundary["provider_or_series_values_accessed"] is False
    assert boundary["private_database_queried"] is False
    assert boundary["predictor_or_outcome_values_accessed"] is False
    assert boundary["quarantined_results_accessed"] is False
