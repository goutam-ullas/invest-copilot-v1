from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.calendar_fold_contract import (
    CANONICAL_SHA256,
    DEFAULT_PATH,
    REPO_ROOT,
    canonical_hash,
    generic_first_test_origin,
    generic_fold_count,
    generic_minimum_n,
    generic_schedule,
    label_count,
    load_and_validate_calendar_fold_contract,
    nested_strategic_first_outer_start,
    nested_strategic_fold_count,
    nested_strategic_minimum_n,
    nested_strategic_schedule,
    validate_calendar_fold_contract,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_canonical_contract_validates() -> None:
    result = load_and_validate_calendar_fold_contract()
    assert result == {
        "valid": True,
        "N_ceiling": 182,
        "strategic_v2_complete_outer_folds": 3,
        "strategic_v2_required_N": 204,
        "pit_v4_maturity_safe_outer_folds": 1,
        "pit_v4_required_N": 202,
        "outcome_access_authorized": False,
        "winner_exists": False,
        "trades_authorized": False,
    }
    assert canonical_hash(_payload()) == CANONICAL_SHA256


def test_bound_files_exist_and_match_byte_hashes() -> None:
    for binding in _payload()["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


@pytest.mark.parametrize(
    ("n_returns", "horizon", "expected"),
    [(0, 1, 0), (1, 1, 1), (2, 3, 0), (3, 3, 1), (20, 3, 18), (182, 12, 171)],
)
def test_label_count_boundaries(n_returns: int, horizon: int, expected: int) -> None:
    assert label_count(n_returns, horizon) == expected


@pytest.mark.parametrize(
    ("function", "kwargs", "message"),
    [
        (label_count, {"n_returns": -1, "horizon": 1}, "n_returns"),
        (label_count, {"n_returns": True, "horizon": 1}, "n_returns"),
        (label_count, {"n_returns": 1, "horizon": 0}, "horizon"),
        (
            generic_fold_count,
            {
                "n_returns": 20, "horizon": 3, "minimum_mature_labels": 4,
                "validation": 0, "step": 2, "holdout": 3,
            },
            "validation",
        ),
        (
            nested_strategic_fold_count,
            {
                "n_returns": 20, "lookback": 4, "inner_folds": 2,
                "inner_validation": 2, "outer_validation": 2, "outer_step": 0,
                "holdout": 3,
            },
            "outer_step",
        ),
    ],
)
def test_arithmetic_rejects_invalid_integer_domains(function, kwargs: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        function(**kwargs)


def test_generic_first_origin_includes_maturity_purge_and_embargo() -> None:
    assert generic_first_test_origin(
        minimum_mature_labels=120, horizon=12, purge=0, embargo=0
    ) == 131
    assert generic_first_test_origin(
        minimum_mature_labels=120, horizon=12, purge=2, embargo=3
    ) == 136


def test_generic_minimum_n_is_exact_threshold() -> None:
    kwargs = {
        "horizon": 12,
        "minimum_mature_labels": 120,
        "validation": 12,
        "step": 12,
        "holdout": 24,
    }
    minimum = generic_minimum_n(**kwargs, folds=3)
    assert minimum == 202
    assert generic_fold_count(n_returns=minimum - 1, **kwargs) == 2
    assert generic_fold_count(n_returns=minimum, **kwargs) == 3


def test_purge_and_embargo_each_raise_generic_minimum_one_for_one() -> None:
    base = generic_minimum_n(
        horizon=12, minimum_mature_labels=120, validation=12, step=12,
        holdout=24, folds=3,
    )
    assert generic_minimum_n(
        horizon=12, minimum_mature_labels=120, validation=12, step=12,
        holdout=24, folds=3, purge=2, embargo=3,
    ) == base + 5


def test_N_182_pit_naive_count_overstates_maturity_safe_count() -> None:
    naive = (label_count(182, 12) - 120 - 24) // 12
    maturity_safe = generic_fold_count(
        n_returns=182, horizon=12, minimum_mature_labels=120,
        validation=12, step=12, holdout=24,
    )
    assert naive == 2
    assert maturity_safe == 1


def test_generic_schedule_matches_half_open_golden_schedule() -> None:
    actual = generic_schedule(
        n_returns=20, horizon=3, minimum_mature_labels=4, purge=1, embargo=1,
        validation=2, step=2, holdout=3,
    )
    expected = copy.deepcopy(_payload()["synthetic_golden_schedules"]["generic_H3"])
    expected.pop("inputs")
    assert actual == expected
    for fold in actual["folds"]:
        train_stop = fold["training_origin_interval"][1]
        test_start = fold["validation_origin_interval"][0]
        assert train_stop - 1 + 3 <= test_start - 1 - 1
        assert fold["purge_interval"][1] == fold["embargo_interval"][0]
        assert fold["embargo_interval"][1] == test_start


def test_generic_schedule_forbids_partial_final_block() -> None:
    schedule = generic_schedule(
        n_returns=19, horizon=3, minimum_mature_labels=4, purge=1, embargo=1,
        validation=2, step=2, holdout=3,
    )
    assert len(schedule["folds"]) == 3
    assert schedule["unused_development_origin_interval"] == [14, 14]
    shorter = generic_schedule(
        n_returns=18, horizon=3, minimum_mature_labels=4, purge=1, embargo=1,
        validation=2, step=2, holdout=3,
    )
    assert len(shorter["folds"]) == 2
    assert shorter["unused_development_origin_interval"] == [12, 13]


def test_nested_first_outer_start_contains_complete_inner_schedule() -> None:
    assert nested_strategic_first_outer_start(
        lookback=84, inner_folds=2, inner_validation=12
    ) == 108
    assert nested_strategic_first_outer_start(
        lookback=84, inner_folds=2, inner_validation=12,
        inner_purge=1, inner_embargo=2, outer_purge=3, outer_embargo=4,
    ) == 118


def test_nested_strategic_minimum_n_is_exact_threshold() -> None:
    kwargs = {
        "lookback": 84,
        "inner_folds": 2,
        "inner_validation": 12,
        "outer_validation": 12,
        "outer_step": 12,
        "holdout": 36,
    }
    minimum = nested_strategic_minimum_n(**kwargs, outer_folds=5)
    assert minimum == 204
    assert nested_strategic_fold_count(n_returns=minimum - 1, **kwargs) == 4
    assert nested_strategic_fold_count(n_returns=minimum, **kwargs) == 5


def test_nested_golden_schedule_is_recomputed_exactly() -> None:
    inputs = _payload()["synthetic_golden_schedules"]["nested_strategic_H1"]["inputs"]
    actual = nested_strategic_schedule(
        n_returns=inputs["N"], lookback=inputs["L"], inner_folds=inputs["K_inner"],
        inner_validation=inputs["V_inner"], inner_purge=inputs["P_inner"],
        inner_embargo=inputs["E_inner"], outer_folds=inputs["K_outer"],
        outer_validation=inputs["V_outer"], outer_step=inputs["S_outer"],
        outer_purge=inputs["P_outer"], outer_embargo=inputs["E_outer"],
        holdout=inputs["Q_holdout"],
    )
    expected = copy.deepcopy(_payload()["synthetic_golden_schedules"]["nested_strategic_H1"])
    expected.pop("inputs")
    assert actual == expected


def test_nested_schedule_rejects_one_month_below_minimum() -> None:
    with pytest.raises(ValueError, match="complete nested schedule"):
        nested_strategic_schedule(
            n_returns=16, lookback=4, inner_folds=2, inner_validation=2,
            inner_purge=1, outer_folds=2, outer_validation=2, outer_step=2,
            outer_purge=1, holdout=3,
        )


def test_N_182_strategic_nominal_count_overstates_joint_nested_count() -> None:
    nominal = 1 + (182 - 36 - 84 - 12) // 12
    joint = nested_strategic_fold_count(
        n_returns=182, lookback=84, inner_folds=2, inner_validation=12,
        outer_validation=12, outer_step=12, holdout=36,
    )
    assert nominal == 5
    assert joint == 3


@pytest.mark.parametrize(
    ("lookback", "inner_folds", "inner_validation", "expected"),
    [(84, 2, 12, 3), (60, 2, 12, 5), (84, 1, 12, 4)],
)
def test_strategic_feasible_envelope_counts(
    lookback: int, inner_folds: int, inner_validation: int, expected: int
) -> None:
    assert nested_strategic_fold_count(
        n_returns=182, lookback=lookback, inner_folds=inner_folds,
        inner_validation=inner_validation, outer_validation=12,
        outer_step=12, holdout=36,
    ) == expected


@pytest.mark.parametrize(
    ("minimum_labels", "validation", "step", "holdout", "expected"),
    [(120, 12, 12, 24, 1), (96, 12, 12, 24, 3), (120, 6, 6, 18, 3)],
)
def test_pit_feasible_envelope_counts(
    minimum_labels: int, validation: int, step: int, holdout: int, expected: int
) -> None:
    assert generic_fold_count(
        n_returns=182, horizon=12, minimum_mature_labels=minimum_labels,
        validation=validation, step=step, holdout=holdout,
    ) == expected


def test_zero_folds_when_first_complete_block_does_not_fit() -> None:
    assert generic_fold_count(
        n_returns=10, horizon=3, minimum_mature_labels=8,
        validation=2, step=2, holdout=1,
    ) == 0
    assert nested_strategic_fold_count(
        n_returns=10, lookback=8, inner_folds=1, inner_validation=2,
        outer_validation=2, outer_step=2, holdout=1,
    ) == 0


@pytest.mark.parametrize(
    ("path", "replacement", "message"),
    [
        (("monthly_index_semantics", "known_by_rule"), "future_labels_allowed", "canonical"),
        (("N_182_assessments", "pit_v4", "maturity_safe_complete_outer_folds"), 2, "canonical"),
        (
            ("N_182_assessments", "strategic_v2", "minimum_N_at_zero_purge_and_embargo"),
            203,
            "canonical",
        ),
        (("completion_state", "winner_exists"), True, "canonical"),
        (("authority", "outcome_access_authorized"), True, "canonical"),
        (("authority", "trades_authorized"), True, "canonical"),
    ],
)
def test_canonical_mutations_fail_closed(path: tuple[str, ...], replacement, message: str) -> None:
    payload = _payload()
    cursor = payload
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = replacement
    with pytest.raises(ValueError, match=message):
        validate_calendar_fold_contract(payload)


def test_extra_top_level_field_fails_even_with_rehashed_module_constant(monkeypatch) -> None:
    payload = _payload()
    payload["unexpected"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract.CANONICAL_SHA256", canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="fields"):
        validate_calendar_fold_contract(payload)


def test_semantic_mutation_fails_even_with_rehashed_module_constant(monkeypatch) -> None:
    payload = _payload()
    payload["monthly_index_semantics"]["partial_block_rule"] = "partial_blocks_allowed"
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract.CANONICAL_SHA256", canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="semantics"):
        validate_calendar_fold_contract(payload)


def test_envelope_count_mutation_fails_even_with_rehashed_module_constant(monkeypatch) -> None:
    payload = _payload()
    payload["feasible_design_envelopes"]["pit_at_N_182_zero_gaps"][0][
        "maximum_complete_outer_folds"
    ] = 2
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract.CANONICAL_SHA256", canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="PIT feasible design envelope"):
        validate_calendar_fold_contract(payload)


def test_nested_golden_mutation_fails_even_with_rehashed_module_constant(monkeypatch) -> None:
    payload = _payload()
    payload["synthetic_golden_schedules"]["nested_strategic_H1"][
        "outer_validation_intervals"
    ][0][0] = 9
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract.CANONICAL_SHA256", canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="nested synthetic golden"):
        validate_calendar_fold_contract(payload)


def test_authority_mutation_fails_even_with_rehashed_module_constant(monkeypatch) -> None:
    payload = _payload()
    payload["authority"]["allocation_authorized"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract.CANONICAL_SHA256", canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="authority"):
        validate_calendar_fold_contract(payload)


def test_binding_path_traversal_fails_even_with_rehashed_module_constant(monkeypatch) -> None:
    payload = _payload()
    payload["bindings"]["date_only_eligibility_ceiling"]["path"] = "../outside.json"
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract.CANONICAL_SHA256", canonical_hash(payload)
    )
    with pytest.raises(ValueError, match="binding identity"):
        validate_calendar_fold_contract(payload)


def test_validator_accepts_only_real_mapping() -> None:
    with pytest.raises(ValueError, match="fields"):
        validate_calendar_fold_contract([])  # type: ignore[arg-type]


def test_contract_contains_no_non_ascii_content() -> None:
    DEFAULT_PATH.read_bytes().decode("ascii")


def test_only_declared_artifact_is_default_path() -> None:
    assert DEFAULT_PATH == (
        Path(REPO_ROOT) / "docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json"
    )
