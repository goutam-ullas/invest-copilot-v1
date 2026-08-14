from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy.calendar_fold_contract_v2 import (
    CANONICAL_SHA256,
    DEFAULT_PATH,
    REPO_ROOT,
    canonical_hash,
    holdout_layout,
    label_count,
    load_and_validate_calendar_fold_contract_v2,
    pit_first_validation_origin,
    pit_fold_count,
    pit_minimum_n,
    pit_schedule,
    strategic_first_outer_start,
    strategic_fold_count,
    strategic_minimum_n,
    strategic_schedule,
    validate_calendar_fold_contract_v2,
)


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


PIT = {
    "horizon": 12,
    "minimum_mature_labels": 120,
    "validation_origins": 12,
    "step_origins": 12,
    "holdout_quantity": 24,
    "holdout_unit": "forecast_origins",
    "label_overlap_purge": 0,
    "publication_gap": 0,
    "pre_holdout_seal": 0,
}

STRATEGIC = {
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
    "pre_holdout_seal": 0,
}


def test_canonical_contract_validates() -> None:
    assert load_and_validate_calendar_fold_contract_v2() == {
        "valid": True,
        "N_ceiling": 182,
        "strategic_complete_folds_at_N_182": 2,
        "strategic_minimum_N_for_five": 208,
        "PIT_complete_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }
    assert canonical_hash(_payload()) == CANONICAL_SHA256


def test_bound_files_exist_and_match_exact_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


@pytest.mark.parametrize(
    ("n_returns", "horizon", "expected"),
    [(0, 1, 0), (1, 1, 1), (11, 12, 0), (12, 12, 1), (182, 12, 171)],
)
def test_label_count_has_half_open_boundaries(
    n_returns: int, horizon: int, expected: int
) -> None:
    assert label_count(n_returns, horizon) == expected


def test_holdout_units_are_explicit_and_not_conflated() -> None:
    origins = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="forecast_origins"
    )
    months = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="return_months"
    )
    assert origins == {
        "unit": "forecast_origins", "requested_quantity": 24, "complete": True,
        "origin_interval": [147, 171], "return_cell_interval": [147, 182],
        "origin_count": 24, "return_cell_count": 35,
    }
    assert months == {
        "unit": "return_months", "requested_quantity": 24, "complete": True,
        "origin_interval": [158, 171], "return_cell_interval": [158, 182],
        "origin_count": 13, "return_cell_count": 24,
    }
    assert origins != months


def test_return_month_holdout_shorter_than_horizon_contains_no_origins() -> None:
    layout = holdout_layout(
        n_returns=20, horizon=12, quantity=11, unit="return_months"
    )
    assert layout["origin_interval"] == [9, 9]
    assert layout["origin_count"] == 0
    assert layout["return_cell_interval"] == [9, 20]


@pytest.mark.parametrize("n_returns,expected", [(182, 0), (202, 2), (212, 2), (213, 3)])
def test_strict_PIT_review_counts(n_returns: int, expected: int) -> None:
    assert pit_fold_count(n_returns=n_returns, **PIT) == expected


def test_strict_PIT_minimum_is_exact() -> None:
    assert pit_minimum_n(folds=3, **PIT) == 213
    assert pit_fold_count(n_returns=212, **PIT) == 2
    assert pit_fold_count(n_returns=213, **PIT) == 3


def test_PIT_champion_freezes_before_any_holdout_return_cell() -> None:
    schedule = pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=0, **PIT
    )
    holdout_start = schedule["holdout"]["return_cell_interval"][0]
    assert schedule["champion_freeze_boundary"] == holdout_start == 178
    for fold in schedule["folds"]:
        assert fold["validation_return_cell_union"][1] <= holdout_start
    assert schedule["folds"][-1]["validation_return_cell_union"] == [155, 178]


def test_N182_rejected_PIT_block_would_cross_holdout_cells() -> None:
    first = pit_first_validation_origin(
        minimum_mature_labels=120, horizon=12
    )
    proposed_validation = [first, first + 12]
    proposed_return_union = [proposed_validation[0], proposed_validation[1] + 11]
    holdout_start = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="forecast_origins"
    )["return_cell_interval"][0]
    assert proposed_return_union == [131, 154]
    assert proposed_return_union[1] > holdout_start == 147
    assert pit_fold_count(n_returns=182, **PIT) == 0


def test_PIT_no_partial_final_block() -> None:
    assert pit_fold_count(n_returns=212, **PIT) == 2
    with pytest.raises(ValueError, match="incomplete block"):
        pit_schedule(
            n_returns=212, requested_folds=3, post_validation_embargo=0, **PIT
        )


def test_PIT_gap_types_are_distinct() -> None:
    schedule = pit_schedule(
        n_returns=40, horizon=3, minimum_mature_labels=4,
        validation_origins=2, step_origins=2, holdout_quantity=3,
        holdout_unit="forecast_origins", label_overlap_purge=2,
        publication_gap=1, post_validation_embargo=4, pre_holdout_seal=2,
        requested_folds=1,
    )
    fold = schedule["folds"][0]
    assert fold["label_overlap_purge_interval"] == [6, 8]
    assert fold["publication_gap_interval"] == [8, 9]
    assert fold["validation_origin_interval"] == [9, 11]
    assert fold["post_validation_embargo_interval"] == [13, 17]
    assert schedule["pre_holdout_seal_interval"] == [33, 35]


@pytest.mark.parametrize("n_returns,expected", [(182, 2), (207, 4), (208, 5)])
def test_strategic_declared_gap_counts(n_returns: int, expected: int) -> None:
    assert strategic_fold_count(n_returns=n_returns, **STRATEGIC) == expected


def test_strategic_minimum_is_exact_208() -> None:
    assert strategic_first_outer_start(
        effective_lookback=84, inner_folds=2, inner_validation=12,
        inner_label_overlap_purge=1, inner_publication_gap=1,
        outer_label_overlap_purge=1, outer_publication_gap=1,
    ) == 112
    assert strategic_minimum_n(outer_folds=5, **STRATEGIC) == 208


def test_every_outer_fold_has_independently_materialized_inner_schedule() -> None:
    schedule = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **STRATEGIC
    )
    assert len(schedule["folds"]) == 5
    assert [fold["outer_validation_return_interval"] for fold in schedule["folds"]] == [
        [112, 124], [124, 136], [136, 148], [148, 160], [160, 172]
    ]
    for outer in schedule["folds"]:
        inner = outer["inner_schedule_recomputed_for_this_outer_fold"]
        assert len(inner) == 2
        assert inner[-1]["validation_return_interval"][1] == (
            outer["outer_training_return_interval"][1]
        )
        assert inner[0]["estimation_return_interval"][1] >= 84
    assert schedule["folds"][0]["inner_schedule_recomputed_for_this_outer_fold"] != (
        schedule["folds"][1]["inner_schedule_recomputed_for_this_outer_fold"]
    )


def test_unembargoed_prior_validation_is_excluded_from_later_training() -> None:
    pit = pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=0, **PIT
    )
    assert pit["folds"][1]["training_origin_interval"] == [0, 131]
    assert pit["folds"][1]["validation_origin_interval"] == [143, 155]
    strategic = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **STRATEGIC
    )
    first_validation_start = strategic["folds"][0]["outer_validation_return_interval"][0]
    assert strategic["folds"][1]["outer_training_return_interval"][1] == first_validation_start
    for outer in strategic["folds"]:
        first_inner_validation_start = outer[
            "inner_schedule_recomputed_for_this_outer_fold"
        ][0]["validation_return_interval"][0]
        assert outer["inner_schedule_recomputed_for_this_outer_fold"][1][
            "estimation_return_interval"
        ][1] == first_inner_validation_start


def test_strategic_champion_freeze_precedes_holdout_cell() -> None:
    schedule = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **STRATEGIC
    )
    assert schedule["champion_freeze_boundary"] == 172
    assert schedule["holdout_return_cell_interval"] == [172, 208]
    assert schedule["folds"][-1]["outer_validation_return_interval"][1] == 172


def test_post_validation_embargo_does_not_masquerade_as_pre_validation_gap() -> None:
    base = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=0,
        outer_post_validation_embargo=0, **STRATEGIC
    )
    embargoed = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=3,
        outer_post_validation_embargo=4, **STRATEGIC
    )
    assert [x["outer_validation_return_interval"] for x in base["folds"]] == [
        x["outer_validation_return_interval"] for x in embargoed["folds"]
    ]
    assert embargoed["folds"][0]["outer_post_validation_embargo_interval"] == [124, 128]
    assert strategic_fold_count(n_returns=182, **STRATEGIC) == 2


def test_strategic_no_partial_final_block() -> None:
    with pytest.raises(ValueError, match="incomplete block"):
        strategic_schedule(
            n_returns=207, outer_folds=5, inner_post_validation_embargo=1,
            outer_post_validation_embargo=1, **STRATEGIC
        )


def test_golden_schedules_are_exact_constructor_outputs() -> None:
    goldens = _payload()["synthetic_golden_schedules"]
    assert goldens["PIT_N_213"] == pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=0, **PIT
    )
    assert goldens["strategic_N_208"] == strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **STRATEGIC
    )


def test_exhaustive_PIT_counts_match_direct_interval_enumeration() -> None:
    for n_returns in range(0, 261):
        layout = holdout_layout(
            n_returns=n_returns, horizon=12, quantity=24, unit="forecast_origins"
        )
        expected = 0
        if layout["complete"]:
            stop = layout["return_cell_interval"][0] - 12 + 1
            start = 131
            while start + 12 <= stop:
                expected += 1
                start += 12
        assert pit_fold_count(n_returns=n_returns, **PIT) == expected


def test_exhaustive_strategic_counts_match_direct_block_enumeration() -> None:
    for n_returns in range(0, 261):
        expected = 0
        if n_returns >= 36:
            development_stop = n_returns - 36
            start = 112
            while start + 12 <= development_stop:
                expected += 1
                start += 12
        assert strategic_fold_count(n_returns=n_returns, **STRATEGIC) == expected


@pytest.mark.parametrize(
    ("function", "kwargs", "message"),
    [
        (label_count, {"n_returns": True, "horizon": 1}, "n_returns"),
        (label_count, {"n_returns": 1, "horizon": 0}, "horizon"),
        (holdout_layout, {"n_returns": 10, "horizon": 2, "quantity": 2, "unit": "days"}, "unit"),
        (pit_fold_count, {"n_returns": 20, "horizon": 3, "minimum_mature_labels": 4, "validation_origins": 0, "step_origins": 2, "holdout_quantity": 3, "holdout_unit": "forecast_origins"}, "validation_origins"),
        (strategic_fold_count, {"n_returns": 20, "effective_lookback": 4, "inner_folds": 2, "inner_validation": 2, "outer_validation": 2, "outer_step": 0, "holdout_return_months": 3}, "outer_step"),
    ],
)
def test_invalid_domains_fail_closed(function, kwargs: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        function(**kwargs)


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        (("index_and_interval_semantics", "partial_blocks_permitted"), True),
        (("holdout_unit_contract", "units_may_be_substituted"), True),
        (("bound_design_assessments", "PIT_v4_rejected", "minimum_N_for_three_folds"), 212),
        (("bound_design_assessments", "strategic_v2_rejected", "complete_outer_folds_at_N_182"), 3),
        (("synthetic_golden_schedules", "PIT_N_213", "champion_freeze_boundary"), 179),
        (("authority", "outcome_access_authorized"), True),
        (("completion_state", "winner_exists"), True),
    ],
)
def test_canonical_mutations_fail_closed(path: tuple[str, ...], replacement) -> None:
    payload = _payload()
    cursor = payload
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = replacement
    with pytest.raises(ValueError, match="canonical"):
        validate_calendar_fold_contract_v2(payload)


def test_semantic_mutation_fails_after_intentional_rehash(monkeypatch) -> None:
    payload = _payload()
    payload["index_and_interval_semantics"]["development_labels_may_use_holdout_return_cells"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v2.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="interval semantics"):
        validate_calendar_fold_contract_v2(payload)


def test_arithmetic_mutation_fails_after_intentional_rehash(monkeypatch) -> None:
    payload = _payload()
    payload["bound_design_assessments"]["strategic_v2_rejected"]["minimum_N_for_five_outer_folds"] = 207
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v2.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="strategic arithmetic"):
        validate_calendar_fold_contract_v2(payload)


def test_gap_taxonomy_mutation_fails_after_intentional_rehash(monkeypatch) -> None:
    payload = _payload()
    payload["gap_taxonomy"]["gaps_are_interchangeable"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v2.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="gap taxonomy"):
        validate_calendar_fold_contract_v2(payload)


def test_envelope_selection_mutation_fails_after_intentional_rehash(monkeypatch) -> None:
    payload = _payload()
    payload["feasible_envelopes"]["selection_or_power_inference_permitted"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v2.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="feasible envelopes"):
        validate_calendar_fold_contract_v2(payload)


def test_golden_mutation_fails_after_intentional_rehash(monkeypatch) -> None:
    payload = copy.deepcopy(_payload())
    payload["synthetic_golden_schedules"]["strategic_N_208"]["folds"][2][
        "inner_schedule_recomputed_for_this_outer_fold"
    ][0]["estimation_return_interval"][1] += 1
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v2.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="strategic golden"):
        validate_calendar_fold_contract_v2(payload)


def test_authority_mutation_fails_after_intentional_rehash(monkeypatch) -> None:
    payload = _payload()
    payload["authority"]["allocation_authorized"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v2.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="authority"):
        validate_calendar_fold_contract_v2(payload)


def test_contract_is_ascii_and_default_path_is_only_v2_artifact() -> None:
    DEFAULT_PATH.read_bytes().decode("ascii")
    assert DEFAULT_PATH == REPO_ROOT / "docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json"
