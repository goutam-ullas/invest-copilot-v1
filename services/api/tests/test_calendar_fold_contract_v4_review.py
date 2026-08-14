from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import calendar_fold_contract_v4 as candidate
from app.fund_policy import calendar_fold_contract_v4_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_accepts_only_date_only_foundation() -> None:
    assert review.load_and_validate_calendar_fold_contract_v4_review() == {
        "valid": True,
        "verdict": "calendar_fold_v4_accepted_as_authoritative_date_only_foundation",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 0,
        "P3_findings": 0,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N_for_five_provisional": 208,
        "date_only_eligibility_proven": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_closes_exact_candidate_and_upstream_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_executable_arithmetic_and_return_cell_controls_remain_true() -> None:
    pit = {
        "horizon": 12, "minimum_mature_labels": 120,
        "validation_origins": 12, "step_origins": 12,
        "holdout_quantity": 24, "holdout_unit": "forecast_origins",
    }
    strategic = {
        "effective_lookback": 84, "inner_folds": 2, "inner_validation": 12,
        "outer_validation": 12, "outer_step": 12, "holdout_return_months": 36,
        "inner_label_overlap_purge": 1, "inner_publication_gap": 1,
        "outer_label_overlap_purge": 1, "outer_publication_gap": 1,
    }
    assert candidate.pit_fold_count(n_returns=182, **pit) == 0
    assert candidate.pit_minimum_n(folds=3, **pit) == 213
    assert candidate.strategic_fold_count(n_returns=182, **strategic) == 2
    assert candidate.strategic_minimum_n(outer_folds=5, **strategic) == 208
    pit_schedule = candidate.pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=12, **pit
    )
    strategic_schedule = candidate.strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **strategic
    )
    candidate.assert_pit_nonreusable_validation_disjoint(pit_schedule)
    candidate.assert_strategic_nonreusable_validation_disjoint(strategic_schedule)


def test_acceptance_scope_is_narrow_and_all_operational_authorities_are_closed() -> None:
    payload = _payload()
    assert payload["severity_counts"] == {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
    assert payload["findings"] == []
    assert payload["acceptance_scope"]["authoritative_date_only_fold_generation"] is True
    assert payload["acceptance_scope"]["authoritative_bound_feasibility_arithmetic"] is True
    assert all(
        value is False
        for key, value in payload["acceptance_scope"].items()
        if key not in {
            "authoritative_date_only_fold_generation",
            "authoritative_bound_feasibility_arithmetic",
        }
    )
    assert all(value is False for value in payload["preserved_authority"].values())
    assert payload["accepted_arithmetic"]["N_208"]["status"] == (
        "provisional_declared_gap_mapping_not_future_design_authority"
    )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted_empirical_preregistration"), "identity"),
        (lambda p: p.update(owner_profile_id="different_owner"), "identity"),
        (
            lambda p: p["bindings"]["calendar_fold_v4_json"].update(role="unbound"),
            "binding identity",
        ),
        (
            lambda p: p["review_boundary"].update(observation_values_accessed=True),
            "no-access boundary",
        ),
        (lambda p: p["severity_counts"].update(P3=1), "severity counts"),
        (lambda p: p["findings"].append({"severity": "P3"}), "findings"),
        (
            lambda p: p["verdict"].update(accepted_as_empirical_preregistration=True),
            "verdict",
        ),
        (
            lambda p: p["accepted_arithmetic"]["N_208"].update(status="accepted"),
            "accepted arithmetic",
        ),
        (
            lambda p: p["accepted_controls"].update(
                development_and_holdout_return_cells_are_disjoint=False
            ),
            "accepted controls",
        ),
        (
            lambda p: p["adversarial_evidence"].update(counterexamples_found=1),
            "adversarial evidence",
        ),
        (lambda p: p["acceptance_scope"].update(outcome_access=True), "acceptance scope"),
        (
            lambda p: p["byte_closure"].update(any_bound_byte_change_invalidates_acceptance=False),
            "byte closure",
        ),
        (lambda p: p["preserved_authority"].update(allocation_authorized=True), "authority"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_semantic_mutations_fail_after_intentional_canonical_rebind(
    monkeypatch, mutate, message: str
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_calendar_fold_contract_v4_review(payload)


def test_unrebound_mutation_fails_at_canonical_boundary() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_calendar_fold_contract_v4_review(payload)


def test_review_artifact_is_ascii_and_uses_exact_requested_path() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json"
    )
