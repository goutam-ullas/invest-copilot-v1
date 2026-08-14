from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import strategic_tournament_v2_review as review
from app.fund_policy.strategic_tournament_v2_review import (
    DEFAULT_PATH,
    EXPECTED_AUTHORITIES,
    EXPECTED_BINDINGS,
    load_and_validate_strategic_tournament_v2_review,
    validate_strategic_tournament_v2_review,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_strategic_tournament_v2_review(payload)


def test_canonical_review_validates_and_rejects_v2_operation():
    assert load_and_validate_strategic_tournament_v2_review() == {
        "valid": True,
        "v2_owner_acceptance": "rejected",
        "v2_outcome_access": "rejected",
        "date_only_preflight_required": True,
        "family_level_v3_required": True,
        "outcome_values_accessed": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_every_reviewed_input_is_bound_by_exact_bytes():
    assert set(EXPECTED_BINDINGS) == {
        "strategic_tournament_v2_preregistration",
        "strategic_tournament_v2_validator",
        "strategic_tournament_v2_tests",
        "outcome_source_manifest",
        "outcome_reconciliation_methodology",
        "outcome_fx_policy_proposal",
        "owner_measurement_policy",
        "dutch_tax_research_acceptance",
    }
    for binding in EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_any_unfrozen_content_mutation_is_rejected():
    payload = _payload()
    payload["findings"]["candidate_multiplicity"]["total_candidates"] = 369
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_strategic_tournament_v2_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(owner_profile_id="another_owner"), "identity differs"),
        (
            lambda p: p["bindings"]["strategic_tournament_v2_preregistration"].update(
                role="accepted_preregistration"
            ),
            "bindings differs",
        ),
        (
            lambda p: p["review_boundary"].update(outcome_values_accessed=True),
            "review boundary differs",
        ),
        (
            lambda p: p["review_boundary"].update(database_rows_accessed=0),
            "review boundary differs",
        ),
        (
            lambda p: p["findings"]["fold_feasibility"].update(
                current_v2_fold_design_feasible_for_every_candidate_at_180_months=True
            ),
            "fold finding differs",
        ),
        (
            lambda p: p["findings"]["current_history"].update(
                sufficient_current_history_demonstrated=True
            ),
            "history finding differs",
        ),
        (
            lambda p: p["findings"]["candidate_multiplicity"].update(
                selection_adjusted_inference_present=True
            ),
            "multiplicity finding differs",
        ),
        (
            lambda p: p["findings"]["holdout_updating"].update(
                final_hyperparameter_freeze_rule_defined=True
            ),
            "holdout_updating finding differs",
        ),
        (
            lambda p: p["findings"]["path_dependence"].update(
                solver_abstention_return_path_defined=True
            ),
            "path_dependence finding differs",
        ),
        (
            lambda p: p["findings"]["solver_reproducibility"].update(
                exact_solver_and_version_bound=True
            ),
            "solver_reproducibility finding differs",
        ),
        (
            lambda p: p["findings"]["cost_realism"].update(
                ranking_basis_is_unambiguous_while_cost_components_are_unresolved=True
            ),
            "cost_realism finding differs",
        ),
        (
            lambda p: p["findings"]["tax_objective_alignment"].update(
                after_tax_candidate_ranking_authorized=True
            ),
            "tax_objective_alignment finding differs",
        ),
        (
            lambda p: p["findings"]["tail_and_benchmark_inference"].update(
                tail_gate_uncertainty_bound=True
            ),
            "tail_and_benchmark_inference finding differs",
        ),
        (
            lambda p: p["verdict"].update(v2_owner_acceptance="accepted"),
            "verdict differs",
        ),
        (lambda p: p["v3_minimum_requirements"].pop(), "v3 requirements differs"),
        (
            lambda p: p["preserved_authorities"].update(outcome_access_authorized=True),
            "authorities differs",
        ),
        (
            lambda p: p["preserved_authorities"].update(trades_authorized=0),
            "authorities differs",
        ),
    ],
)
def test_semantic_rebinding_cannot_weaken_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_review_boundary_and_every_authority_remain_closed():
    payload = _payload()
    for field, value in payload["review_boundary"].items():
        if field != "source_scope":
            assert value is False
    assert payload["preserved_authorities"] == EXPECTED_AUTHORITIES
    assert all(value is False for value in EXPECTED_AUTHORITIES.values())


def test_review_requires_date_only_preflight_and_family_level_v3():
    payload = _payload()
    assert payload["findings"]["current_history"]["date_only_preflight_required"] is True
    assert payload["verdict"]["family_level_strategic_tournament_v3_required"] is True
    assert payload["verdict"]["v2_outcome_access"] == "rejected"
