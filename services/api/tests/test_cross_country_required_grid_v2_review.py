import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_required_grid_v2_review as review
from app.fund_policy.cross_country_required_grid_v2_review import (
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    load_and_validate_cross_country_required_grid_v2_review,
    validate_cross_country_required_grid_v2_review,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _rebound_rejection(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_cross_country_required_grid_v2_review(payload)


def test_repository_review_rejects_v2_and_keeps_every_authority_closed():
    assert load_and_validate_cross_country_required_grid_v2_review() == {
        "valid": True,
        "classification": "additive_independent_review",
        "reviewed_candidate": "rejected_as_unpopulated_requirements_foundation",
        "reviewed_v2_preserved": True,
        "findings": 7,
        "external_access_performed": False,
        "metadata_population_authorized": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_final_v2_json_code_tests_and_upstream_by_exact_bytes():
    assert set(EXPECTED_BINDINGS) == {
        "reviewed_v2_json", "reviewed_v2_validator", "reviewed_v2_tests",
        "v1_grid_review", "provider_shortlist_review", "pit_v5_review",
        "pit_v6_candidate", "fold_v1_review", "fold_v2_candidate",
        "strategic_v2_review", "pit_v4_review",
    }
    for path_text, digest, _role in EXPECTED_BINDINGS.values():
        assert hashlib.sha256((review.REPO_ROOT / path_text).read_bytes()).hexdigest() == digest


def test_reviewed_v2_files_remain_exactly_unchanged():
    expected = {
        "reviewed_v2_json": "471c3fbf0c60299118367aab0b8f138ff184d662f8c2fe63a92d5d9b33d4370a",
        "reviewed_v2_validator": "7521b1ef4cfec9e4b6018eb07d1ef104f217b3d82d86bcef5bef17839ffe0174",
        "reviewed_v2_tests": "db96617e7d4ea727a8df35b2b30791e53232338ff23c2ee96b87901496682eb6",
    }
    for name, digest in expected.items():
        path = review.REPO_ROOT / EXPECTED_BINDINGS[name][0]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_plain_mutation_fails_canonical_binding():
    payload = _payload()
    payload["verdict"]["accepted_as_unpopulated_requirements_foundation"] = True
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_cross_country_required_grid_v2_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (lambda p: p["bindings"]["reviewed_v2_json"].update(role="accepted_foundation"), "binding reviewed_v2_json differs"),
        (lambda p: p["review_boundary"].update(web_or_external_access_performed=True), "review boundary differs"),
        (lambda p: p["review_boundary"].update(provider_or_series_values_accessed=0), "review boundary differs"),
        (lambda p: p["verdict"].update(accepted_as_unpopulated_requirements_foundation=True), "verdict semantics differ"),
        (lambda p: p["verdict"].update(template_structure_complete_claim_accepted=True), "verdict semantics differ"),
        (lambda p: p["verdict"].update(phase_zero_or_metadata_population_may_start=True), "verdict semantics differ"),
        (lambda p: p["ranked_findings"][0].update(severity="P3"), "ranked_findings semantics differ"),
        (lambda p: p["ranked_findings"][1].update(required_remediation="canonical_hash_only"), "ranked_findings semantics differ"),
        (lambda p: p["ranked_findings"].pop(), "ranked_findings semantics differ"),
        (lambda p: p["observed_rebind_attacks"].update(canonical_hash_recomputed_for_each_synthetic_mutation=False), "observed_rebind_attacks semantics differ"),
        (lambda p: p["observed_rebind_attacks"]["accepted_schema_contradictions"].pop(), "observed_rebind_attacks semantics differ"),
        (lambda p: p["observed_rebind_attacks"].update(candidate_files_changed_for_attacks=True), "observed_rebind_attacks semantics differ"),
        (lambda p: p["required_successor_contract"].update(deterministic_atomic_expansion_and_expected_cardinality=False), "required_successor_contract semantics differ"),
        (lambda p: p["required_successor_contract"].pop("component_series_feature_dependency_graph"), "required_successor_contract semantics differ"),
        (lambda p: p["required_successor_contract"].update(canonical_hash_alone_sufficient=True), "required_successor_contract semantics differ"),
        (lambda p: p["completion_sequence"].pop(), "completion_sequence semantics differ"),
        (lambda p: p["completion_sequence"].__setitem__(0, "accept_v2"), "completion_sequence semantics differ"),
        (lambda p: p["authority"].update(metadata_population_authorized=True), "authority semantics differ"),
        (lambda p: p["authority"].update(series_value_fetch_authorized=True), "authority semantics differ"),
        (lambda p: p["authority"].update(trades_authorized=0), "authority semantics differ"),
    ],
)
def test_hash_rebinding_cannot_weaken_review_semantics(monkeypatch, mutate, message):
    _rebound_rejection(monkeypatch, mutate, message)


def test_review_encodes_every_requested_rejection_dimension():
    payload = _payload()
    titles = {finding["title"] for finding in payload["ranked_findings"]}
    assert titles == {
        "templates_are_not_an_atomic_expansion",
        "schema_and_completion_semantics_can_be_weakened_after_rebinding",
        "regional_and_global_predictor_topologies_are_missing",
        "multi_series_feature_graph_is_absent",
        "gap_attachment_is_not_complete_or_computable",
        "licensing_dimensions_are_not_decision_complete",
        "bound_successor_foundations_remain_pending",
    }
    successor = payload["required_successor_contract"]
    assert successor["deterministic_atomic_expansion_and_expected_cardinality"] is True
    assert successor["country_regional_global_and_owner_topologies"] is True
    assert successor["component_series_feature_dependency_graph"] is True
    assert successor["bidirectional_gap_applicability_and_coverage"] is True
    assert successor["time_territory_activity_and_pairwise_license_evidence"] is True


def test_no_access_and_all_authorities_remain_closed():
    payload = _payload()
    assert all(value is False for value in payload["authority"].values())
    boundary = payload["review_boundary"]
    assert boundary["web_or_external_access_performed"] is False
    assert boundary["provider_metadata_or_endpoints_accessed"] is False
    assert boundary["provider_or_series_values_accessed"] is False
    assert boundary["private_database_queried"] is False
    assert boundary["predictor_or_outcome_values_accessed"] is False
