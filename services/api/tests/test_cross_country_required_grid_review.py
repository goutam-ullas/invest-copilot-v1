import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_required_grid_review as review
from app.fund_policy.cross_country_required_grid_review import (
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    load_and_validate_cross_country_required_grid_review,
    validate_cross_country_required_grid_review,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_cross_country_required_grid_review(payload)


def test_repository_review_rejects_candidate_as_frozen_foundation():
    assert load_and_validate_cross_country_required_grid_review() == {
        "valid": True,
        "classification": "additive_independent_review",
        "candidate_foundation": "rejected",
        "candidate_preserved": True,
        "v2_atomic_foundation_required": True,
        "findings": 6,
        "external_access_performed": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_all_candidate_and_governance_inputs_are_bound_by_exact_bytes():
    assert set(EXPECTED_BINDINGS) == {
        "candidate_required_grid",
        "candidate_validator",
        "candidate_tests",
        "provider_shortlist",
        "shortlist_independent_review",
        "market_lineage_final_overlay",
        "market_lineage_clean_review",
        "owner_outcome_manifest",
        "outcome_reconciliation_methodology",
        "outcome_fx_policy_proposal",
        "pit_v5_feature_contract",
        "calendar_fold_contract",
    }
    for binding in EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_candidate_bytes_remain_exactly_the_reviewed_candidate():
    candidate = review.REPO_ROOT / EXPECTED_BINDINGS["candidate_required_grid"]["path"]
    assert hashlib.sha256(candidate.read_bytes()).hexdigest() == (
        "14caa23c60ba1b46519984bcc9478958b077a7714c4c0741a9dfff63c91130a2"
    )


def test_any_unfrozen_review_mutation_is_rejected():
    payload = _payload()
    payload["verdict"]["accepted_as_frozen_requirements_foundation"] = True
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_cross_country_required_grid_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["candidate_required_grid"].update(role="accepted_foundation"),
            "bindings differs",
        ),
        (
            lambda p: p["review_boundary"].update(external_access_performed=True),
            "review boundary differs",
        ),
        (
            lambda p: p["review_boundary"].update(provider_or_series_values_accessed=0),
            "review boundary differs",
        ),
        (
            lambda p: p["verdict"].update(accepted_as_frozen_requirements_foundation=True),
            "verdict semantics differ",
        ),
        (
            lambda p: p["verdict"].update(v2_atomic_requirements_foundation_required=False),
            "verdict semantics differ",
        ),
        (
            lambda p: p["ranked_findings"][0].update(severity="P3"),
            "ranked_findings semantics differ",
        ),
        (
            lambda p: p["ranked_findings"][5].update(
                required_remediation="canonical_hash_is_enough"
            ),
            "ranked_findings semantics differ",
        ),
        (
            lambda p: p["required_v2_atomic_cell_template"].update(
                scalar_key_fields_only=False
            ),
            "required_v2_atomic_cell_template semantics differ",
        ),
        (
            lambda p: p["required_v2_atomic_cell_template"]["country_panel_outcomes"].append(
                "global_equity"
            ),
            "required_v2_atomic_cell_template semantics differ",
        ),
        (
            lambda p: p["required_v2_atomic_cell_template"]["required_cell_fields"].pop(),
            "required_v2_atomic_cell_template semantics differ",
        ),
        (
            lambda p: p["multidimensional_vintage_contract"].update(
                actual_snapshot_alone_confers_PIT_authority=True
            ),
            "multidimensional_vintage_contract semantics differ",
        ),
        (
            lambda p: p["multidimensional_vintage_contract"]["required_facets"].pop(),
            "multidimensional_vintage_contract semantics differ",
        ),
        (
            lambda p: p["multidimensional_license_contract"].update(
                single_exclusive_license_state_sufficient=True
            ),
            "multidimensional_license_contract semantics differ",
        ),
        (
            lambda p: p["multidimensional_license_contract"][
                "required_activity_permissions"
            ].remove("AI_or_ML_processing"),
            "multidimensional_license_contract semantics differ",
        ),
        (
            lambda p: p["required_v2_gap_taxonomy"]["required_gap_ids"].remove(
                "local_equity_total_returns"
            ),
            "required_v2_gap_taxonomy semantics differ",
        ),
        (
            lambda p: p["required_v2_gap_taxonomy"].update(
                every_unresolved_atomic_cell_requires_gap_id=False
            ),
            "required_v2_gap_taxonomy semantics differ",
        ),
        (
            lambda p: p["required_v2_bindings"].update(
                transitive_binding_alone_sufficient=True
            ),
            "required_v2_bindings semantics differ",
        ),
        (
            lambda p: p["required_v2_bindings"]["must_directly_bind"].remove(
                "pit_v5_feature_contract"
            ),
            "required_v2_bindings semantics differ",
        ),
        (
            lambda p: p["required_v2_semantic_validation"].update(
                canonical_hash_alone_sufficient=True
            ),
            "required_v2_semantic_validation semantics differ",
        ),
        (
            lambda p: p["required_v2_semantic_validation"].update(
                topology_compatibility_test_required=False
            ),
            "required_v2_semantic_validation semantics differ",
        ),
        (
            lambda p: p["completion_sequence"].pop(),
            "completion_sequence semantics differ",
        ),
        (
            lambda p: p["authority"].update(phase_zero_reconciliation_authorized=True),
            "authority semantics differ",
        ),
        (
            lambda p: p["authority"].update(trades_authorized=0),
            "authority semantics differ",
        ),
    ],
)
def test_hash_rebound_mutations_cannot_weaken_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_v2_requires_atomic_equity_vintage_license_gap_and_semantic_controls():
    payload = _payload()
    atomic = payload["required_v2_atomic_cell_template"]
    assert atomic["scalar_key_fields_only"] is True
    assert "local_equity_total_return" in atomic["country_panel_outcomes"]
    assert "global_equity" not in atomic["country_panel_outcomes"]
    assert "global_equity" in atomic["owner_bridge_sleeves"]
    assert len(payload["multidimensional_vintage_contract"]["required_facets"]) == 9
    assert len(payload["multidimensional_license_contract"]["required_activity_permissions"]) == 12
    assert len(payload["required_v2_gap_taxonomy"]["required_gap_ids"]) == 20
    assert payload["required_v2_semantic_validation"]["canonical_hash_alone_sufficient"] is False


def test_all_downstream_authorities_remain_closed():
    payload = _payload()
    assert all(value is False for value in payload["authority"].values())
    assert payload["review_boundary"]["external_access_performed"] is False
    assert payload["review_boundary"]["provider_or_series_values_accessed"] is False
