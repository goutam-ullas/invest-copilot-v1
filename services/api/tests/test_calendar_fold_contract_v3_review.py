from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import calendar_fold_contract_v3 as candidate
from app.fund_policy import calendar_fold_contract_v3_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_rejects_v3() -> None:
    assert review.load_and_validate_calendar_fold_contract_v3_review() == {
        "valid": True,
        "verdict": "calendar_fold_v3_rejected",
        "critical_findings": 1,
        "high_findings": 1,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N_for_five_provisional": 208,
        "successor_gates_unmet": 6,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_v3_and_upstream_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_PIT_return_cell_reuse_defect_reproduces() -> None:
    schedule = candidate.pit_schedule(
        n_returns=213,
        horizon=12,
        minimum_mature_labels=120,
        validation_origins=12,
        step_origins=12,
        holdout_quantity=24,
        holdout_unit="forecast_origins",
        requested_folds=3,
    )
    prior, following = schedule["folds"][:2]
    assert prior["validation_return_cell_union"] == [131, 154]
    assert prior["validation_reusable_at_boundary"] == 154
    assert following["validation_origin_interval"][0] == 143
    assert following["training_return_cell_interval"] == [0, 142]
    assert following["validation_origin_interval"][0] < prior[
        "validation_reusable_at_boundary"
    ]
    assert max(
        prior["validation_return_cell_union"][0],
        following["training_return_cell_interval"][0],
    ) == 131
    assert min(
        prior["validation_return_cell_union"][1],
        following["training_return_cell_interval"][1],
    ) == 142


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("status", "accepted_authoritative_empirical_preregistration"),
        ("purpose", "authorize_live_trading_and_holdout_access"),
        ("owner_profile_id", "different_owner"),
        ("as_of_date", "2099-01-01"),
    ],
)
def test_bound_v3_identity_rebind_weakness_reproduces(
    monkeypatch, field: str, replacement: str
) -> None:
    payload = json.loads(candidate.DEFAULT_PATH.read_text(encoding="utf-8"))
    payload[field] = replacement
    monkeypatch.setattr(candidate, "CANONICAL_SHA256", candidate.canonical_hash(payload))
    assert candidate.validate_calendar_fold_contract_v3(payload)["valid"] is True


def test_positive_arithmetic_and_provisional_N208_are_preserved() -> None:
    pit = {
        "horizon": 12,
        "minimum_mature_labels": 120,
        "validation_origins": 12,
        "step_origins": 12,
        "holdout_quantity": 24,
        "holdout_unit": "forecast_origins",
    }
    strategic = {
        "effective_lookback": 84,
        "inner_folds": 2,
        "inner_validation": 12,
        "outer_validation": 12,
        "outer_step": 12,
        "holdout_return_months": 36,
        "inner_label_overlap_purge": 1,
        "inner_publication_gap": 1,
        "outer_label_overlap_purge": 1,
        "outer_publication_gap": 1,
    }
    assert candidate.pit_fold_count(n_returns=182, **pit) == 0
    assert candidate.pit_minimum_n(folds=3, **pit) == 213
    assert candidate.strategic_fold_count(n_returns=182, **strategic) == 2
    assert candidate.strategic_minimum_n(outer_folds=5, **strategic) == 208
    assert _payload()["accepted_arithmetic"]["strategic"]["N_208_status"] == (
        "provisional_declared_gap_mapping_not_future_design_authority"
    )


def test_passed_controls_are_preserved_without_accepting_v3() -> None:
    zero = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=0, unit="forecast_origins"
    )
    origins = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="forecast_origins"
    )
    months = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="return_months"
    )
    strategic = candidate.strategic_schedule(
        n_returns=208,
        effective_lookback=84,
        inner_folds=2,
        inner_validation=12,
        outer_folds=5,
        outer_validation=12,
        outer_step=12,
        holdout_return_months=36,
        inner_label_overlap_purge=1,
        inner_publication_gap=1,
        outer_label_overlap_purge=1,
        outer_publication_gap=1,
    )
    assert zero["origin_count"] == zero["return_cell_count"] == 0
    assert origins["return_cell_count"] == 35
    assert months["origin_count"] == 13
    assert origins != months
    assert len(strategic["folds"]) == 5
    assert all(
        len(fold["inner_schedule_recomputed_for_this_outer_fold"]) == 2
        for fold in strategic["folds"]
    )
    assert strategic["folds"][-1]["outer_validation_return_interval"] == [160, 172]
    assert strategic["holdout_return_cell_interval"] == [172, 208]
    assert strategic["champion_freeze_boundary"] == 172


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted"), "identity differs"),
        (
            lambda p: p["bindings"]["calendar_fold_v3_json"].update(
                role="accepted_candidate"
            ),
            "binding identity differs",
        ),
        (
            lambda p: p["review_boundary"].update(observation_values_accessed=True),
            "no-data boundary differs",
        ),
        (
            lambda p: p["verdict"].update(
                calendar_fold_v3_accepted_as_authoritative_date_only_foundation=True
            ),
            "rejection verdict differs",
        ),
        (
            lambda p: p["accepted_arithmetic"]["PIT"].update(folds_at_N_182=1),
            "accepted arithmetic differs",
        ),
        (
            lambda p: p["accepted_arithmetic"]["strategic"].update(
                N_208_status="accepted_future_design"
            ),
            "accepted arithmetic differs",
        ),
        (
            lambda p: p["accepted_controls"].update(
                development_and_holdout_return_cells_are_disjoint=False
            ),
            "accepted controls differ",
        ),
        (
            lambda p: p["adversarial_evidence"]["PIT_return_cell_reuse"].update(
                unauthorized_overlap_count=0
            ),
            "adversarial evidence differs",
        ),
        (
            lambda p: p["findings"][0].update(severity="low"),
            "findings differ",
        ),
        (
            lambda p: p["required_successor_gates"].update(
                PIT_nonreusable_validation_return_cells_are_disjoint_from_later_training=(
                    "complete"
                )
            ),
            "successor gates differ",
        ),
        (
            lambda p: p["preserved_authority"].update(outcome_access_authorized=True),
            "authority differs",
        ),
        (
            lambda p: p["preserved_authority"].update(trades_authorized=True),
            "authority differs",
        ),
    ],
)
def test_review_semantic_mutations_fail_after_intentional_rehash(
    monkeypatch, mutate, message: str
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_calendar_fold_contract_v3_review(payload)


def test_review_canonical_mutation_fails_before_semantic_validation() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_calendar_fold_contract_v3_review(payload)


def test_review_artifact_is_ascii() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
