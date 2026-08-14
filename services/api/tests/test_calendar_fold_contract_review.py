from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import calendar_fold_contract_review as review
from app.fund_policy.calendar_fold_contract_review import (
    DEFAULT_PATH,
    load_and_validate_calendar_fold_contract_review,
    strategic_declared_gap_fold_count,
    strategic_declared_gap_minimum_n,
    strict_holdout_fold_count,
    strict_holdout_minimum_n,
    validate_calendar_fold_contract_review,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_preserves_rejection() -> None:
    assert load_and_validate_calendar_fold_contract_review() == {
        "valid": True,
        "verdict": "calendar_contract_rejected",
        "critical_findings": 1,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N": 208,
        "successor_gates_unmet": 12,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_candidate_and_source_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


@pytest.mark.parametrize(
    ("n_returns", "expected"),
    [(182, 0), (202, 2), (212, 2), (213, 3)],
)
def test_strict_PIT_holdout_count_boundaries(n_returns: int, expected: int) -> None:
    assert strict_holdout_fold_count(
        n_returns=n_returns, horizon=12, minimum_mature_labels=120,
        validation=12, step=12, holdout_origins=24,
    ) == expected


def test_strict_PIT_minimum_is_exact_boundary() -> None:
    kwargs = {
        "horizon": 12,
        "minimum_mature_labels": 120,
        "validation": 12,
        "step": 12,
        "holdout_origins": 24,
    }
    minimum = strict_holdout_minimum_n(**kwargs, folds=3)
    assert minimum == 213
    assert strict_holdout_fold_count(n_returns=minimum - 1, **kwargs) == 2
    assert strict_holdout_fold_count(n_returns=minimum, **kwargs) == 3


def test_last_development_label_is_disjoint_only_with_strict_stop() -> None:
    horizon = 12
    holdout_start = 147
    candidate_last_origin = 142
    strict_last_origin = 135
    assert candidate_last_origin + horizon > holdout_start
    assert strict_last_origin + horizon <= holdout_start
    assert min(candidate_last_origin + horizon, holdout_start + horizon) - holdout_start == 7


def test_strategic_declared_gap_counts_and_minimum() -> None:
    kwargs = {
        "lookback": 84,
        "inner_folds": 2,
        "inner_validation": 12,
        "outer_validation": 12,
        "outer_step": 12,
        "holdout": 36,
        "inner_purge": 1,
        "inner_embargo": 1,
        "outer_purge": 1,
        "outer_embargo": 1,
    }
    assert strategic_declared_gap_fold_count(n_returns=182, **kwargs) == 2
    minimum = strategic_declared_gap_minimum_n(outer_folds=5, **kwargs)
    assert minimum == 208
    assert strategic_declared_gap_fold_count(n_returns=minimum - 1, **kwargs) == 4
    assert strategic_declared_gap_fold_count(n_returns=minimum, **kwargs) == 5


def test_holdout_unit_arithmetic_is_explicit() -> None:
    horizon = 12
    origins = 24
    return_cells = 24
    assert origins + horizon - 1 == 35
    assert return_cells - horizon + 1 == 13


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (
            lambda p: p["bindings"]["calendar_fold_candidate"].update(
                role="replacement_candidate"
            ),
            "binding identity differs",
        ),
        (
            lambda p: p["review_boundary"].update(observation_values_accessed=True),
            "no-value-access boundary differs",
        ),
        (
            lambda p: p["review_boundary"].update(return_values_computed=0),
            "no-value-access boundary differs",
        ),
        (
            lambda p: p["verdict"].update(calendar_contract_accepted_as_authoritative=True),
            "rejection verdict differs",
        ),
        (
            lambda p: p["rederived_arithmetic"]["PIT_strict_holdout"].update(
                strict_complete_outer_folds_at_N_182=1
            ),
            "strict PIT fold arithmetic differs",
        ),
        (
            lambda p: p["rederived_arithmetic"]["PIT_strict_holdout"].update(
                strict_minimum_N_for_three_folds=212
            ),
            "strict PIT findings differ",
        ),
        (
            lambda p: p["rederived_arithmetic"]["strategic_declared_gaps"].update(
                complete_outer_folds_at_N_182=3
            ),
            "declared strategic gap arithmetic differs",
        ),
        (
            lambda p: p["rederived_arithmetic"]["strategic_declared_gaps"].update(
                minimum_N_for_five_outer_folds=204
            ),
            "declared strategic gap arithmetic differs",
        ),
        (
            lambda p: p["rederived_arithmetic"]["holdout_unit"].update(
                unit_semantics_resolved=True
            ),
            "holdout unit finding differs",
        ),
        (lambda p: p["findings"][0].update(severity="medium"), "ranked findings differ"),
        (
            lambda p: p["required_successor_gates"].update(
                strict_underlying_return_cell_holdout_isolation="complete"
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
def test_semantic_mutations_fail_closed(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_calendar_fold_contract_review(payload)


def test_canonical_mutation_fails_before_semantic_validation() -> None:
    payload = _payload()
    payload["verdict"]["outcome_access_accepted"] = True
    with pytest.raises(ValueError, match="canonical content"):
        validate_calendar_fold_contract_review(payload)


def test_contract_contains_only_ASCII() -> None:
    DEFAULT_PATH.read_bytes().decode("ascii")
