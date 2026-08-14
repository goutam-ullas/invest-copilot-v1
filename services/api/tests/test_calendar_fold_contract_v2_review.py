from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import calendar_fold_contract_v2 as candidate
from app.fund_policy import calendar_fold_contract_v2_review as review
from app.fund_policy.calendar_fold_contract_v2_review import (
    DEFAULT_PATH,
    load_and_validate_calendar_fold_contract_v2_review,
    validate_calendar_fold_contract_v2_review,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_rejects_v2() -> None:
    assert load_and_validate_calendar_fold_contract_v2_review() == {
        "valid": True,
        "verdict": "calendar_fold_v2_rejected",
        "high_findings": 3,
        "medium_findings": 2,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N_for_five": 208,
        "successor_gates_unmet": 8,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_v2_and_review_chain_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_positive_parameter_arithmetic_is_preserved() -> None:
    assert candidate.pit_fold_count(
        n_returns=182, horizon=12, minimum_mature_labels=120,
        validation_origins=12, step_origins=12, holdout_quantity=24,
        holdout_unit="forecast_origins",
    ) == 0
    assert candidate.pit_minimum_n(
        folds=3, horizon=12, minimum_mature_labels=120,
        validation_origins=12, step_origins=12, holdout_quantity=24,
        holdout_unit="forecast_origins",
    ) == 213
    strategic = {
        "effective_lookback": 84, "inner_folds": 2, "inner_validation": 12,
        "outer_validation": 12, "outer_step": 12, "holdout_return_months": 36,
        "inner_label_overlap_purge": 1, "inner_publication_gap": 1,
        "outer_label_overlap_purge": 1, "outer_publication_gap": 1,
    }
    assert candidate.strategic_fold_count(n_returns=182, **strategic) == 2
    assert candidate.strategic_minimum_n(outer_folds=5, **strategic) == 208


def test_zero_forecast_origin_holdout_reproduces_phantom_cells() -> None:
    layout = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=0, unit="forecast_origins"
    )
    assert layout["origin_interval"] == [171, 171]
    assert layout["origin_count"] == 0
    assert layout["return_cell_interval"] == [171, 182]
    assert layout["return_cell_count"] == 11
    assert layout["return_cell_interval"] != [182, 182]


def test_oversized_seal_reproduces_negative_domain_and_false_validity_claim() -> None:
    schedule = candidate.pit_schedule(
        n_returns=5, horizon=2, minimum_mature_labels=1,
        validation_origins=1, step_origins=1, holdout_quantity=1,
        holdout_unit="forecast_origins", requested_folds=0,
        pre_holdout_seal=10,
    )
    assert schedule["pre_holdout_seal_interval"] == [-7, 3]
    assert schedule["champion_freeze_boundary"] == -7
    assert schedule["champion_freeze_precedes_any_holdout_return_cell"] is True


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["index_and_interval_semantics"].update(
            champion_freeze_rule="champion_may_freeze_after_holdout"
        ),
        lambda p: p["index_and_interval_semantics"].update(
            prior_validation_reuse_rule="validation_may_be_reused_immediately"
        ),
        lambda p: p["holdout_unit_contract"].update(
            forecast_origins_definition="holdout_units_are_interchangeable"
        ),
        lambda p: p["gap_taxonomy"].update(
            post_validation_embargo="post_validation_embargo_has_no_effect"
        ),
    ],
)
def test_bound_v2_semantic_rebind_weakness_reproduces(
    monkeypatch, mutate
) -> None:
    payload = json.loads(candidate.DEFAULT_PATH.read_text(encoding="utf-8"))
    mutate(payload)
    monkeypatch.setattr(candidate, "CANONICAL_SHA256", candidate.canonical_hash(payload))
    assert candidate.validate_calendar_fold_contract_v2(payload)["valid"] is True


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (
            lambda p: p["bindings"]["calendar_fold_v2_json"].update(
                role="accepted_candidate"
            ),
            "binding identity differs",
        ),
        (
            lambda p: p["review_boundary"].update(observation_values_accessed=True),
            "no-value boundary differs",
        ),
        (
            lambda p: p["verdict"].update(
                calendar_fold_v2_accepted_as_authoritative_date_only_foundation=True
            ),
            "rejection verdict differs",
        ),
        (
            lambda p: p["accepted_arithmetic"]["PIT"].update(folds_at_N_182=1),
            "positive arithmetic differs",
        ),
        (
            lambda p: p["accepted_arithmetic"]["PIT"].update(
                minimum_N_for_three_folds=212
            ),
            "positive arithmetic differs",
        ),
        (
            lambda p: p["accepted_arithmetic"]["strategic"].update(
                minimum_N_for_five_folds=207
            ),
            "positive arithmetic differs",
        ),
        (
            lambda p: p["accepted_arithmetic"]["holdout_units"].update(
                units_are_interchangeable=True
            ),
            "positive arithmetic differs",
        ),
        (
            lambda p: p["adversarial_evidence"]["zero_forecast_origin_holdout"].update(
                actual_phantom_return_cell_count=0
            ),
            "adversarial evidence differs",
        ),
        (
            lambda p: p["adversarial_evidence"]["oversized_pre_holdout_seal"].update(
                actual_champion_freeze_boundary=0
            ),
            "adversarial evidence differs",
        ),
        (
            lambda p: p["adversarial_evidence"]["semantic_rebind_attacks"].update(
                accepted_mutation_count=0
            ),
            "adversarial evidence differs",
        ),
        (lambda p: p["findings"][0].update(severity="medium"), "findings differ"),
        (
            lambda p: p["findings"][2].update(
                finding="semantic_rebind_is_not_a_governance_problem"
            ),
            "findings differ",
        ),
        (
            lambda p: p["required_successor_gates"].update(
                zero_holdout_identity_is_exact="complete"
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
        validate_calendar_fold_contract_v2_review(payload)


def test_review_canonical_mutation_fails_before_semantic_validation() -> None:
    payload = _payload()
    payload["verdict"]["outcome_or_source_value_access_accepted"] = True
    with pytest.raises(ValueError, match="canonical content"):
        validate_calendar_fold_contract_v2_review(payload)


def test_review_artifact_is_ascii() -> None:
    DEFAULT_PATH.read_bytes().decode("ascii")
