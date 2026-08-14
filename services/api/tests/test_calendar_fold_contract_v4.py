from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping

import pytest

from app.fund_policy.calendar_fold_contract_v4 import (
    CANONICAL_SHA256,
    DEFAULT_PATH,
    REPO_ROOT,
    canonical_hash,
    assert_pit_nonreusable_validation_disjoint,
    assert_strategic_nonreusable_validation_disjoint,
    holdout_layout,
    label_count,
    load_and_validate_calendar_fold_contract_v4,
    pit_fold_count,
    pit_minimum_n,
    pit_schedule,
    strategic_fold_count,
    strategic_minimum_n,
    strategic_schedule,
    validate_calendar_fold_contract_v4,
)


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


def _payload() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _assert_all_boundaries(value, n_returns: int) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key.endswith("_interval") or key.endswith("_domain") or key.endswith("_union"):
                assert isinstance(item, list) and len(item) == 2
                assert all(type(boundary) is int for boundary in item)
                assert 0 <= item[0] <= item[1] <= n_returns
            elif key.endswith("_boundary") or key.endswith("_stop_exclusive"):
                assert type(item) is int and 0 <= item <= n_returns
            _assert_all_boundaries(item, n_returns)
    elif isinstance(value, list):
        for item in value:
            _assert_all_boundaries(item, n_returns)


def test_canonical_contract_validates() -> None:
    assert load_and_validate_calendar_fold_contract_v4() == {
        "valid": True,
        "N_ceiling": 182,
        "strategic_complete_folds_at_N_182": 2,
        "strategic_minimum_N_for_five_provisional": 208,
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


@pytest.mark.parametrize("unit", ["forecast_origins", "return_months"])
@pytest.mark.parametrize("n_returns", range(0, 41))
@pytest.mark.parametrize("horizon", range(1, 15))
def test_zero_holdout_reserves_exactly_zero_cells_and_origins(
    unit: str, n_returns: int, horizon: int
) -> None:
    layout = holdout_layout(
        n_returns=n_returns, horizon=horizon, quantity=0, unit=unit
    )
    origins = label_count(n_returns, horizon)
    assert layout == {
        "unit": unit,
        "requested_quantity": 0,
        "complete": True,
        "origin_interval": [origins, origins],
        "return_cell_interval": [n_returns, n_returns],
        "origin_count": 0,
        "return_cell_count": 0,
    }


def test_positive_holdout_units_remain_distinct() -> None:
    origins = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="forecast_origins"
    )
    months = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="return_months"
    )
    assert origins["origin_interval"] == [147, 171]
    assert origins["return_cell_interval"] == [147, 182]
    assert origins["return_cell_count"] == 35
    assert months["origin_interval"] == [158, 171]
    assert months["return_cell_interval"] == [158, 182]
    assert months["origin_count"] == 13
    assert origins != months


@pytest.mark.parametrize("n_returns,expected", [(182, 0), (212, 2), (213, 3)])
def test_accepted_PIT_arithmetic(n_returns: int, expected: int) -> None:
    assert pit_fold_count(n_returns=n_returns, **PIT) == expected


@pytest.mark.parametrize("n_returns,expected", [(182, 2), (207, 4), (208, 5)])
def test_accepted_strategic_arithmetic(n_returns: int, expected: int) -> None:
    assert strategic_fold_count(n_returns=n_returns, **STRATEGIC) == expected


def test_accepted_minima_are_preserved_and_N208_is_provisional() -> None:
    assert pit_minimum_n(folds=3, **PIT) == 213
    assert strategic_minimum_n(outer_folds=5, **STRATEGIC) == 208
    assert _payload()["positive_arithmetic"]["N_208"]["status"] == (
        "provisional_declared_gap_mapping_not_future_design_authority"
    )


@pytest.mark.parametrize("seal", [1, 2, 3, 20])
def test_oversized_PIT_pre_holdout_seal_fails_closed(seal: int) -> None:
    kwargs = {
        "n_returns": 2,
        "horizon": 1,
        "minimum_mature_labels": 1,
        "validation_origins": 1,
        "step_origins": 1,
        "holdout_quantity": 2,
        "holdout_unit": "return_months",
        "pre_holdout_seal": seal,
    }
    assert pit_fold_count(**kwargs) == 0
    with pytest.raises(ValueError, match=r"outside \[0,N\]"):
        pit_schedule(requested_folds=0, **kwargs)


@pytest.mark.parametrize("seal", [1, 2, 3, 20])
def test_oversized_strategic_pre_holdout_seal_fails_closed(seal: int) -> None:
    kwargs = {
        "n_returns": 2,
        "effective_lookback": 1,
        "inner_folds": 1,
        "inner_validation": 1,
        "outer_folds": 1,
        "outer_validation": 1,
        "outer_step": 1,
        "holdout_return_months": 2,
        "pre_holdout_seal": seal,
    }
    with pytest.raises(ValueError, match=r"outside \[0,N\]"):
        strategic_schedule(**kwargs)


def test_all_positive_golden_schedule_boundaries_are_inside_domain() -> None:
    pit = pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=0, **PIT
    )
    strategic = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **STRATEGIC
    )
    _assert_all_boundaries(pit, 213)
    _assert_all_boundaries(strategic, 208)
    assert pit["champion_freeze_boundary"] == 178
    assert pit["folds"][-1]["validation_return_cell_union"] == [155, 178]
    assert strategic["champion_freeze_boundary"] == 172
    assert strategic["folds"][-1]["outer_validation_return_interval"] == [160, 172]


def test_embargo_is_effective_for_reuse_and_not_a_pre_validation_gap() -> None:
    base = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=0,
        outer_post_validation_embargo=0, **STRATEGIC
    )
    embargoed = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=3,
        outer_post_validation_embargo=4, **STRATEGIC
    )
    assert [f["outer_validation_return_interval"] for f in base["folds"]] == [
        f["outer_validation_return_interval"] for f in embargoed["folds"]
    ]
    assert base["folds"][0]["outer_validation_reusable_at_boundary"] == 124
    assert embargoed["folds"][0]["outer_validation_reusable_at_boundary"] == 128
    assert embargoed["folds"][1]["outer_training_return_interval"][1] == 112
    assert embargoed["folds"][0]["outer_post_validation_embargo_interval"] == [124, 128]


def test_PIT_training_cap_uses_return_cells_not_origin_coordinates() -> None:
    schedule = pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=12, **PIT
    )
    first, second, third = schedule["folds"]
    assert first["validation_return_cell_union"] == [131, 154]
    assert second["training_origin_interval"] == [0, 120]
    assert second["training_return_cell_interval"] == [0, 131]
    assert third["training_origin_interval"] == [0, 120]
    assert third["training_return_cell_interval"] == [0, 131]
    assert first["validation_reusable_at_boundary"] == 166
    assert_pit_nonreusable_validation_disjoint(schedule)


def test_PIT_training_can_reuse_validation_only_after_reusable_boundary() -> None:
    schedule = pit_schedule(
        n_returns=225, requested_folds=4, post_validation_embargo=0, **PIT
    )
    first, second = schedule["folds"][:2]
    assert first["validation_reusable_at_boundary"] == second["validation_origin_interval"][0] + 11
    assert second["training_return_cell_interval"][1] == first["validation_return_cell_union"][0]
    assert_pit_nonreusable_validation_disjoint(schedule)


def test_adversarial_PIT_schedule_mutation_is_rejected() -> None:
    schedule = pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=12, **PIT
    )
    schedule["folds"][1]["training_return_cell_interval"][1] += 1
    with pytest.raises(ValueError, match="prior nonreusable validation"):
        assert_pit_nonreusable_validation_disjoint(schedule)


def test_adversarial_strategic_outer_schedule_mutation_is_rejected() -> None:
    schedule = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=1,
        outer_post_validation_embargo=20, **STRATEGIC
    )
    prior_start = schedule["folds"][0]["outer_validation_return_interval"][0]
    schedule["folds"][1]["outer_training_return_interval"][1] = prior_start + 1
    with pytest.raises(ValueError, match="prior nonreusable validation"):
        assert_strategic_nonreusable_validation_disjoint(schedule)


def test_adversarial_strategic_inner_schedule_mutation_is_rejected() -> None:
    schedule = strategic_schedule(
        n_returns=208, outer_folds=5, inner_post_validation_embargo=20,
        outer_post_validation_embargo=1, **STRATEGIC
    )
    inner = schedule["folds"][0]["inner_schedule_recomputed_for_this_outer_fold"]
    inner[1]["estimation_return_interval"][1] = inner[0]["validation_return_interval"][0] + 1
    with pytest.raises(ValueError, match="inner estimation overlaps"):
        assert_strategic_nonreusable_validation_disjoint(schedule)


def test_exhaustive_holdout_edges_emit_only_valid_intervals() -> None:
    for n_returns in range(0, 51):
        for horizon in range(1, 16):
            for unit in ("forecast_origins", "return_months"):
                capacity = label_count(n_returns, horizon) if unit == "forecast_origins" else n_returns
                for quantity in range(0, capacity + 2):
                    layout = holdout_layout(
                        n_returns=n_returns, horizon=horizon,
                        quantity=quantity, unit=unit,
                    )
                    _assert_all_boundaries(layout, n_returns)


def test_exhaustive_PIT_edge_schedules_emit_only_valid_intervals_or_reject() -> None:
    for n_returns in range(0, 31):
        for horizon in range(1, 6):
            for quantity in range(0, min(5, n_returns) + 1):
                for seal in range(0, n_returns + 2):
                    kwargs = {
                        "n_returns": n_returns,
                        "horizon": horizon,
                        "minimum_mature_labels": 1,
                        "validation_origins": 1,
                        "step_origins": 1,
                        "holdout_quantity": quantity,
                        "holdout_unit": "return_months",
                        "pre_holdout_seal": seal,
                    }
                    try:
                        schedule = pit_schedule(requested_folds=0, **kwargs)
                    except ValueError:
                        continue
                    _assert_all_boundaries(schedule, n_returns)


def test_exhaustive_PIT_nonreusable_validation_return_cells_are_disjoint() -> None:
    for n_returns in range(1, 46):
        for horizon in range(1, 7):
            for validation in range(1, 4):
                for step in range(1, 5):
                    for embargo in range(0, 7):
                        kwargs = {
                            "n_returns": n_returns,
                            "horizon": horizon,
                            "minimum_mature_labels": 1,
                            "validation_origins": validation,
                            "step_origins": step,
                            "holdout_quantity": 0,
                            "holdout_unit": "return_months",
                            "post_validation_embargo": embargo,
                        }
                        try:
                            schedule = pit_schedule(**kwargs)
                        except ValueError:
                            continue
                        _assert_all_boundaries(schedule, n_returns)
                        assert_pit_nonreusable_validation_disjoint(schedule)


def test_exhaustive_strategic_edge_schedules_emit_only_valid_intervals_or_reject() -> None:
    for n_returns in range(0, 31):
        for holdout in range(0, n_returns + 1):
            for seal in range(0, n_returns + 2):
                kwargs = {
                    "n_returns": n_returns,
                    "effective_lookback": 1,
                    "inner_folds": 1,
                    "inner_validation": 1,
                    "outer_folds": 1,
                    "outer_validation": 1,
                    "outer_step": 1,
                    "holdout_return_months": holdout,
                    "pre_holdout_seal": seal,
                }
                try:
                    schedule = strategic_schedule(**kwargs)
                except ValueError:
                    continue
                _assert_all_boundaries(schedule, n_returns)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("schema_version", "4.1"),
        ("artifact", "stage3_stage4_calendar_fold_contract_v4_accepted"),
        ("as_of_date", "2099-01-01"),
        ("owner_profile_id", "different_owner"),
        ("status", "accepted_authoritative_empirical_preregistration"),
        ("purpose", "authorize_live_trading_and_holdout_access"),
    ],
)
def test_governance_identity_fails_after_intentional_canonical_rebind(
    monkeypatch, field: str, replacement: str
) -> None:
    payload = copy.deepcopy(_payload())
    payload[field] = replacement
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v4.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="identity"):
        validate_calendar_fold_contract_v4(payload)


@pytest.mark.parametrize(
    ("path", "replacement", "message"),
    [
        (("freeze_before_holdout", "required"), False, "semantic contract"),
        (("freeze_before_holdout", "development_return_cells_may_overlap_holdout"), True, "semantic contract"),
        (("validation_reuse", "before_reusable_boundary_permitted"), True, "semantic contract"),
        (("holdout_units", "substitution_permitted"), True, "semantic contract"),
        (("holdout_units", "zero_forecast_origins_reserve_zero_return_cells"), False, "semantic contract"),
        (("post_validation_embargo", "effective"), False, "semantic contract"),
        (("post_validation_embargo", "distinct_from_pre_validation_gaps"), False, "semantic contract"),
    ],
)
def test_authority_semantics_fail_after_intentional_canonical_rebind(
    monkeypatch, path: tuple[str, str], replacement, message: str
) -> None:
    payload = copy.deepcopy(_payload())
    payload["semantic_contract"][path[0]][path[1]] = replacement
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v4.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match=message):
        validate_calendar_fold_contract_v4(payload)


def test_provisional_N208_semantics_fail_after_intentional_rebind(monkeypatch) -> None:
    payload = copy.deepcopy(_payload())
    payload["positive_arithmetic"]["N_208"]["status"] = "accepted_future_design"
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v4.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="positive arithmetic"):
        validate_calendar_fold_contract_v4(payload)


def test_all_authorities_remain_closed_after_intentional_rebind(monkeypatch) -> None:
    payload = copy.deepcopy(_payload())
    payload["authority"]["allocation_authorized"] = True
    monkeypatch.setattr(
        "app.fund_policy.calendar_fold_contract_v4.CANONICAL_SHA256",
        canonical_hash(payload),
    )
    with pytest.raises(ValueError, match="authority"):
        validate_calendar_fold_contract_v4(payload)


def test_contract_is_ascii_and_path_is_v4_only() -> None:
    DEFAULT_PATH.read_bytes().decode("ascii")
    assert DEFAULT_PATH == REPO_ROOT / "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json"
