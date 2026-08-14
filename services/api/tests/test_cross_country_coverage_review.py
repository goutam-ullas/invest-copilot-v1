import copy
import hashlib
import json

import pytest

from app.fund_policy import cross_country_coverage_review as review
from app.fund_policy.cross_country_coverage_review import (
    DEFAULT_PATH,
    EXPECTED_BINDINGS,
    load_and_validate_cross_country_coverage_review,
    validate_cross_country_coverage_review,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_cross_country_coverage_review(payload)


def test_repository_independent_review_validates_as_shortlist_only():
    assert load_and_validate_cross_country_coverage_review() == {
        "valid": True,
        "classification": "metadata_only_provider_shortlist",
        "cross_country_feasibility": "not_established",
        "successor_grid_required": True,
        "vendor_access_authorized": False,
        "series_value_fetch_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_all_upstream_governance_artifacts_are_bound_by_exact_bytes():
    assert set(EXPECTED_BINDINGS) == {
        "coverage_shortlist",
        "market_lineage_final_overlay",
        "market_lineage_clean_review",
        "outcome_source_manifest",
        "outcome_reconciliation_methodology",
        "outcome_fx_policy_proposal",
    }
    for binding in EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_any_unfrozen_content_mutation_is_rejected():
    payload = _payload()
    payload["verdict"]["cross_country_feasibility_established"] = True
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_cross_country_coverage_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["coverage_shortlist"].update(role="feasibility_matrix"),
            "bindings differs",
        ),
        (
            lambda p: p["review_boundary"].update(additional_external_access_performed=True),
            "review boundary differs",
        ),
        (
            lambda p: p["review_boundary"].update(series_values_accessed=0),
            "review boundary differs",
        ),
        (
            lambda p: p["classification_correction"].update(
                accepted_classification="complete_cross_country_feasibility_matrix"
            ),
            "classification differs",
        ),
        (
            lambda p: p["required_successor_artifact"].update(
                zero_unresolved_required_cells_before_power_claim=False
            ),
            "successor gate weakened",
        ),
        (
            lambda p: p["required_successor_artifact"]["required_predictor_concepts"].pop(),
            "predictors differs",
        ),
        (
            lambda p: p["required_successor_artifact"]["required_sleeves"].pop(),
            "sleeves differs",
        ),
        (
            lambda p: p["required_successor_artifact"]["required_grid_fields"].pop(),
            "required_successor_artifact semantics differ",
        ),
        (
            lambda p: p["license_gate"].update(
                public_availability_implies_model_use_permission=True
            ),
            "license gate weakened",
        ),
        (
            lambda p: p["license_gate"]["enforceable_states"].pop(),
            "license states differs",
        ),
        (
            lambda p: p["outcome_topology_gate"]["country_local_panel"].update(
                duplicate_global_outcome_across_country_rows_permitted=True
            ),
            "topology gate weakened",
        ),
        (
            lambda p: p["outcome_topology_gate"]["global_time_series"].update(
                country_replication_permitted=True
            ),
            "topology gate weakened",
        ),
        (
            lambda p: p["existing_entitlement_gate"].update(phase_zero_required=False),
            "entitlement gate weakened",
        ),
        (
            lambda p: p["vintage_authority_gate"].update(
                provider_level_true_vintage_label_is_sufficient=True
            ),
            "vintage gate weakened",
        ),
        (
            lambda p: p["vintage_authority_gate"]["permitted_states"].reverse(),
            "vintage states differs",
        ),
        (
            lambda p: p["panel_gate"].update(
                two_way_clustered_standard_errors_alone_always_sufficient=True
            ),
            "panel gate weakened",
        ),
        (
            lambda p: p["EUR_transfer_gate"].update(named_time_holdout_required=False),
            "EUR transfer gate weakened",
        ),
        (
            lambda p: p["verdict"].update(series_level_coverage_verified=True),
            "verdict weakened",
        ),
        (
            lambda p: p["preserved_gates"].update(vendor_purchase_authorized=True),
            "preserved gates differs",
        ),
        (
            lambda p: p["preserved_gates"].update(trades_authorized=0),
            "preserved gates differs",
        ),
    ],
)
def test_semantic_rebinding_cannot_weaken_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_all_value_vendor_allocation_and_trade_authority_stays_closed():
    payload = _payload()
    assert all(value is False for value in payload["preserved_gates"].values())
    assert payload["classification_correction"]["original_matrix_must_remain_unchanged"] is True
    assert payload["verdict"]["provider_shortlist_retained"] is True
    assert payload["verdict"]["cross_country_feasibility_established"] is False
