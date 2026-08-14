"""Results-blind, holdout-isolated calendar and nested-fold contract v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json"
CANONICAL_SHA256 = "48ac6f2b0998378f7fa5fb27d9366c771d79bd8faa9df2d2bb77122255ffb3aa"

EXPECTED_BINDINGS = {
    "rejected_v1_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json",
        "7c33fbaa1ca3619e235e7f61d1e314756b5b987cd62e317435f2f311de308529",
        "rejected_predecessor_not_authority",
    ),
    "v1_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-independent-review-2026-08-07.json",
        "cbef234f407c532f24d6659ff9ddd12cb6a7fa61f16cf3a439800ce27f9ab45e",
        "binding_arithmetic_and_remediation_authority",
    ),
    "date_only_ceiling": (
        "docs/fund/stage3-stage4-date-only-eligibility-ceiling-2026-08-07.json",
        "7c106a9f050d650c40c10a1d92514beb55ce7ef70c72986563445e9ee768c3cf",
        "metadata_only_N_182_upper_ceiling",
    ),
    "rejected_pit_v4_design": (
        "docs/fund/stage3-pit-v4-continuous-forecast-design-2026-08-07.json",
        "78451fed8b5296eb63faaace792234b0ef93d99ab9ab0c59d5f63ec603f9e3aa",
        "bound_rejected_PIT_parameters_not_authority",
    ),
    "rejected_strategic_v2_design": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-2026-08-07.json",
        "c880f8e08b0f6be7a9ffd171652f9b8ac18d62f60e7324fb0bd800a682e0ff6e",
        "bound_rejected_strategic_parameters_not_authority",
    ),
}

EXPECTED_AUTHORITY = {
    "source_value_access_authorized": False,
    "outcome_access_authorized": False,
    "calibration_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "champion_or_winner_selection_authorized": False,
    "factor_or_model_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _integer(name: str, value: int, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def label_count(n_returns: int, horizon: int) -> int:
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    return max(0, n_returns - horizon + 1)


def holdout_layout(
    *, n_returns: int, horizon: int, quantity: int, unit: str
) -> dict[str, Any]:
    """Return exact origin and underlying-return-cell intervals for either holdout unit."""
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    quantity = _integer("quantity", quantity, 0)
    if unit not in {"forecast_origins", "return_months"}:
        raise ValueError("unit must be forecast_origins or return_months")
    origins = label_count(n_returns, horizon)
    capacity = origins if unit == "forecast_origins" else n_returns
    complete = quantity <= capacity
    if not complete:
        return {
            "unit": unit,
            "requested_quantity": quantity,
            "complete": False,
            "origin_interval": [0, origins],
            "return_cell_interval": [0, n_returns],
            "origin_count": origins,
            "return_cell_count": n_returns,
        }
    if unit == "forecast_origins":
        origin_start = origins - quantity
        cell_start = origin_start
    else:
        cell_start = n_returns - quantity
        origin_start = min(origins, cell_start)
        if quantity < horizon:
            origin_start = origins
    return {
        "unit": unit,
        "requested_quantity": quantity,
        "complete": True,
        "origin_interval": [origin_start, origins],
        "return_cell_interval": [cell_start, n_returns],
        "origin_count": origins - origin_start,
        "return_cell_count": n_returns - cell_start,
    }


def pit_first_validation_origin(
    *, minimum_mature_labels: int, horizon: int,
    label_overlap_purge: int = 0, publication_gap: int = 0,
) -> int:
    return (
        _integer("minimum_mature_labels", minimum_mature_labels, 1)
        + _integer("horizon", horizon, 1)
        - 1
        + _integer("label_overlap_purge", label_overlap_purge, 0)
        + _integer("publication_gap", publication_gap, 0)
    )


def pit_fold_count(
    *, n_returns: int, horizon: int, minimum_mature_labels: int,
    validation_origins: int, step_origins: int, holdout_quantity: int,
    holdout_unit: str, label_overlap_purge: int = 0,
    publication_gap: int = 0, pre_holdout_seal: int = 0,
) -> int:
    validation_origins = _integer("validation_origins", validation_origins, 1)
    step_origins = _integer("step_origins", step_origins, 1)
    pre_holdout_seal = _integer("pre_holdout_seal", pre_holdout_seal, 0)
    layout = holdout_layout(
        n_returns=n_returns, horizon=horizon, quantity=holdout_quantity, unit=holdout_unit
    )
    if not layout["complete"]:
        return 0
    first = pit_first_validation_origin(
        minimum_mature_labels=minimum_mature_labels,
        horizon=horizon,
        label_overlap_purge=label_overlap_purge,
        publication_gap=publication_gap,
    )
    # Any development label must mature at or before the sealed holdout-cell boundary.
    development_stop = max(
        0, layout["return_cell_interval"][0] - pre_holdout_seal - horizon + 1
    )
    numerator = development_stop - first - validation_origins
    return 0 if numerator < 0 else 1 + numerator // step_origins


def pit_minimum_n(*, folds: int, **kwargs: Any) -> int:
    folds = _integer("folds", folds, 1)
    for n_returns in range(100_001):
        if pit_fold_count(n_returns=n_returns, **kwargs) >= folds:
            return n_returns
    raise ValueError("no PIT minimum found within supported synthetic domain")


def pit_schedule(
    *, n_returns: int, horizon: int, minimum_mature_labels: int,
    validation_origins: int, step_origins: int, holdout_quantity: int,
    holdout_unit: str, requested_folds: int | None = None,
    label_overlap_purge: int = 0, publication_gap: int = 0,
    post_validation_embargo: int = 0, pre_holdout_seal: int = 0,
) -> dict[str, Any]:
    post_validation_embargo = _integer(
        "post_validation_embargo", post_validation_embargo, 0
    )
    available = pit_fold_count(
        n_returns=n_returns, horizon=horizon,
        minimum_mature_labels=minimum_mature_labels,
        validation_origins=validation_origins, step_origins=step_origins,
        holdout_quantity=holdout_quantity, holdout_unit=holdout_unit,
        label_overlap_purge=label_overlap_purge,
        publication_gap=publication_gap, pre_holdout_seal=pre_holdout_seal,
    )
    count = available if requested_folds is None else _integer("requested_folds", requested_folds, 0)
    if count > available:
        raise ValueError("requested PIT schedule has an incomplete block")
    layout = holdout_layout(
        n_returns=n_returns, horizon=horizon, quantity=holdout_quantity, unit=holdout_unit
    )
    first = pit_first_validation_origin(
        minimum_mature_labels=minimum_mature_labels, horizon=horizon,
        label_overlap_purge=label_overlap_purge, publication_gap=publication_gap,
    )
    folds = []
    for number in range(count):
        start = first + number * step_origins
        maturity_cutoff = start - label_overlap_purge - publication_gap
        train_stop = max(0, maturity_cutoff - horizon + 1)
        for prior in folds:
            if prior["validation_reusable_at_boundary"] > start:
                train_stop = min(train_stop, prior["validation_origin_interval"][0])
        end = start + validation_origins
        training_cell_stop = 0 if train_stop == 0 else train_stop + horizon - 1
        folds.append({
            "fold": number + 1,
            "training_origin_interval": [0, train_stop],
            "training_return_cell_interval": [0, training_cell_stop],
            "label_overlap_purge_interval": [maturity_cutoff, start - publication_gap],
            "publication_gap_interval": [start - publication_gap, start],
            "validation_origin_interval": [start, end],
            "validation_return_cell_union": [start, end + horizon - 1],
            "post_validation_embargo_interval": [
                end + horizon - 1, end + horizon - 1 + post_validation_embargo
            ],
            "validation_reusable_at_boundary": end + horizon - 1 + post_validation_embargo,
        })
    freeze = layout["return_cell_interval"][0] - pre_holdout_seal
    return {
        "return_cell_domain": [0, n_returns],
        "label_origin_domain": [0, label_count(n_returns, horizon)],
        "holdout": layout,
        "pre_holdout_seal_interval": [freeze, layout["return_cell_interval"][0]],
        "development_origin_stop_exclusive": max(0, freeze - horizon + 1),
        "folds": folds,
        "champion_freeze_boundary": freeze,
        "champion_freeze_precedes_any_holdout_return_cell": True,
        "partial_blocks_used": False,
    }


def strategic_first_outer_start(
    *, effective_lookback: int, inner_folds: int, inner_validation: int,
    inner_label_overlap_purge: int, inner_publication_gap: int,
    outer_label_overlap_purge: int, outer_publication_gap: int,
) -> int:
    return (
        _integer("effective_lookback", effective_lookback, 1)
        + _integer("inner_label_overlap_purge", inner_label_overlap_purge, 0)
        + _integer("inner_publication_gap", inner_publication_gap, 0)
        + _integer("inner_folds", inner_folds, 1)
        * _integer("inner_validation", inner_validation, 1)
        + _integer("outer_label_overlap_purge", outer_label_overlap_purge, 0)
        + _integer("outer_publication_gap", outer_publication_gap, 0)
    )


def strategic_fold_count(
    *, n_returns: int, effective_lookback: int, inner_folds: int,
    inner_validation: int, outer_validation: int, outer_step: int,
    holdout_return_months: int, inner_label_overlap_purge: int = 0,
    inner_publication_gap: int = 0, outer_label_overlap_purge: int = 0,
    outer_publication_gap: int = 0, pre_holdout_seal: int = 0,
) -> int:
    n_returns = _integer("n_returns", n_returns, 0)
    outer_validation = _integer("outer_validation", outer_validation, 1)
    outer_step = _integer("outer_step", outer_step, 1)
    holdout_return_months = _integer("holdout_return_months", holdout_return_months, 0)
    pre_holdout_seal = _integer("pre_holdout_seal", pre_holdout_seal, 0)
    if holdout_return_months > n_returns:
        return 0
    first = strategic_first_outer_start(
        effective_lookback=effective_lookback, inner_folds=inner_folds,
        inner_validation=inner_validation,
        inner_label_overlap_purge=inner_label_overlap_purge,
        inner_publication_gap=inner_publication_gap,
        outer_label_overlap_purge=outer_label_overlap_purge,
        outer_publication_gap=outer_publication_gap,
    )
    development_stop = n_returns - holdout_return_months - pre_holdout_seal
    numerator = development_stop - first - outer_validation
    return 0 if numerator < 0 else 1 + numerator // outer_step


def strategic_minimum_n(*, outer_folds: int, **kwargs: Any) -> int:
    outer_folds = _integer("outer_folds", outer_folds, 1)
    for n_returns in range(100_001):
        if strategic_fold_count(n_returns=n_returns, **kwargs) >= outer_folds:
            return n_returns
    raise ValueError("no strategic minimum found within supported synthetic domain")


def strategic_schedule(
    *, n_returns: int, effective_lookback: int, inner_folds: int,
    inner_validation: int, outer_folds: int, outer_validation: int,
    outer_step: int, holdout_return_months: int,
    inner_label_overlap_purge: int = 0, inner_publication_gap: int = 0,
    inner_post_validation_embargo: int = 0, outer_label_overlap_purge: int = 0,
    outer_publication_gap: int = 0, outer_post_validation_embargo: int = 0,
    pre_holdout_seal: int = 0,
) -> dict[str, Any]:
    inner_post_validation_embargo = _integer(
        "inner_post_validation_embargo", inner_post_validation_embargo, 0
    )
    outer_post_validation_embargo = _integer(
        "outer_post_validation_embargo", outer_post_validation_embargo, 0
    )
    available = strategic_fold_count(
        n_returns=n_returns, effective_lookback=effective_lookback,
        inner_folds=inner_folds, inner_validation=inner_validation,
        outer_validation=outer_validation, outer_step=outer_step,
        holdout_return_months=holdout_return_months,
        inner_label_overlap_purge=inner_label_overlap_purge,
        inner_publication_gap=inner_publication_gap,
        outer_label_overlap_purge=outer_label_overlap_purge,
        outer_publication_gap=outer_publication_gap,
        pre_holdout_seal=pre_holdout_seal,
    )
    outer_folds = _integer("outer_folds", outer_folds, 1)
    if outer_folds > available:
        raise ValueError("requested strategic schedule has an incomplete block")
    first = strategic_first_outer_start(
        effective_lookback=effective_lookback, inner_folds=inner_folds,
        inner_validation=inner_validation,
        inner_label_overlap_purge=inner_label_overlap_purge,
        inner_publication_gap=inner_publication_gap,
        outer_label_overlap_purge=outer_label_overlap_purge,
        outer_publication_gap=outer_publication_gap,
    )
    folds = []
    for number in range(outer_folds):
        outer_start = first + number * outer_step
        outer_gap_start = outer_start - outer_label_overlap_purge - outer_publication_gap
        outer_training_stop = outer_gap_start
        for prior in folds:
            if prior["outer_validation_reusable_at_boundary"] > outer_start:
                outer_training_stop = min(
                    outer_training_stop, prior["outer_validation_return_interval"][0]
                )
        inner_first = outer_training_stop - inner_folds * inner_validation
        inner_schedules = []
        for inner_number in range(inner_folds):
            start = inner_first + inner_number * inner_validation
            nominal_estimate_stop = (
                start - inner_label_overlap_purge - inner_publication_gap
            )
            estimate_stop = nominal_estimate_stop
            for prior in inner_schedules:
                if prior["validation_reusable_at_boundary"] > start:
                    estimate_stop = min(
                        estimate_stop, prior["validation_return_interval"][0]
                    )
            end = start + inner_validation
            inner_schedules.append({
                "fold": inner_number + 1,
                "estimation_return_interval": [0, estimate_stop],
                "label_overlap_purge_interval": [
                    nominal_estimate_stop, start - inner_publication_gap
                ],
                "publication_gap_interval": [start - inner_publication_gap, start],
                "validation_return_interval": [start, end],
                "post_validation_embargo_interval": [
                    end, end + inner_post_validation_embargo
                ],
                "validation_reusable_at_boundary": end + inner_post_validation_embargo,
            })
        outer_end = outer_start + outer_validation
        folds.append({
            "fold": number + 1,
            "outer_training_return_interval": [0, outer_training_stop],
            "inner_schedule_recomputed_for_this_outer_fold": inner_schedules,
            "outer_label_overlap_purge_interval": [
                outer_gap_start, outer_start - outer_publication_gap
            ],
            "outer_publication_gap_interval": [
                outer_start - outer_publication_gap, outer_start
            ],
            "outer_validation_return_interval": [outer_start, outer_end],
            "outer_post_validation_embargo_interval": [
                outer_end, outer_end + outer_post_validation_embargo
            ],
            "outer_validation_reusable_at_boundary": (
                outer_end + outer_post_validation_embargo
            ),
        })
    holdout_start = n_returns - holdout_return_months
    freeze = holdout_start - pre_holdout_seal
    return {
        "return_cell_domain": [0, n_returns],
        "folds": folds,
        "pre_holdout_seal_interval": [freeze, holdout_start],
        "champion_freeze_boundary": freeze,
        "holdout_return_cell_interval": [holdout_start, n_returns],
        "champion_freeze_precedes_any_holdout_return_cell": True,
        "partial_blocks_used": False,
    }


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("calendar v2 binding registry differs")
    root = repo_root.resolve()
    for key, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        if not _strict_equal(bindings[key], expected):
            raise ValueError("calendar v2 binding identity differs")
        relative = Path(expected_path)
        path = repo_root / relative
        if (
            relative.is_absolute() or ".." in relative.parts or path.is_symlink()
            or root not in path.resolve().parents or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha
        ):
            raise ValueError("calendar v2 binding is missing or changed")


def validate_calendar_fold_contract_v2(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status",
        "purpose", "bindings", "research_boundary", "index_and_interval_semantics",
        "gap_taxonomy", "holdout_unit_contract", "bound_design_assessments",
        "feasible_envelopes", "synthetic_golden_schedules", "completion_state", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar v2 fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar v2 differs from canonical content")
    if payload["schema_version"] != "2.0" or payload["artifact"] != "stage3_stage4_calendar_fold_contract_v2":
        raise ValueError("calendar v2 identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    boundary = payload["research_boundary"]
    if any(boundary[key] is not False for key in boundary if key != "inputs_used"):
        raise ValueError("calendar v2 research boundary differs")
    semantics = payload["index_and_interval_semantics"]
    required_semantics = {
        "return_cells_are_half_open": True,
        "origin_intervals_are_half_open": True,
        "touching_boundaries_overlap": False,
        "partial_blocks_permitted": False,
        "development_labels_may_use_holdout_return_cells": False,
    }
    for key, expected in required_semantics.items():
        if semantics.get(key) is not expected:
            raise ValueError("calendar v2 interval semantics differ")
    taxonomy = payload["gap_taxonomy"]
    if (
        set(taxonomy) != {
            "label_overlap_purge", "publication_gap", "post_validation_embargo",
            "pre_holdout_seal", "legacy_strategic_mapping", "gaps_are_interchangeable",
        }
        or taxonomy.get("gaps_are_interchangeable") is not False
        or "pre_validation_information_gap" not in taxonomy.get("legacy_strategic_mapping", "")
        or "separately_materializes" not in taxonomy.get("legacy_strategic_mapping", "")
    ):
        raise ValueError("calendar v2 gap taxonomy differs")
    units = payload["holdout_unit_contract"]
    origin_layout = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="forecast_origins"
    )
    month_layout = holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="return_months"
    )
    if (
        units.get("supported_units") != ["forecast_origins", "return_months"]
        or units.get("units_may_be_substituted") is not False
        or units.get("bound_PIT_review_calculation_unit") != "forecast_origins"
        or units.get("bound_PIT_Q") != 24
        or units.get("bound_PIT_24_origins_span_return_months")
        != origin_layout["return_cell_count"]
        or units.get("alternative_24_return_months_contain_origins")
        != month_layout["origin_count"]
        or units.get("future_design_unit_selected") is not False
    ):
        raise ValueError("calendar v2 holdout unit contract differs")
    strategic = payload["bound_design_assessments"]["strategic_v2_rejected"]
    strategic_kwargs = strategic["parameters"].copy()
    strategic_n = strategic_kwargs.pop("N")
    required = strategic_kwargs.pop("required_outer_folds")
    if (
        strategic_fold_count(n_returns=strategic_n, **strategic_kwargs) != 2
        or strategic_minimum_n(outer_folds=required, **strategic_kwargs) != 208
        or strategic["complete_outer_folds_at_N_182"] != 2
        or strategic["minimum_N_for_five_outer_folds"] != 208
    ):
        raise ValueError("calendar v2 strategic arithmetic differs")
    pit = payload["bound_design_assessments"]["PIT_v4_rejected"]
    pit_kwargs = pit["parameters"].copy()
    pit_n = pit_kwargs.pop("N")
    pit_required = pit_kwargs.pop("required_folds")
    if (
        pit_fold_count(n_returns=pit_n, **pit_kwargs) != 0
        or pit_minimum_n(folds=pit_required, **pit_kwargs) != 213
        or pit["strict_complete_folds_at_N_182"] != 0
        or pit["minimum_N_for_three_folds"] != 213
    ):
        raise ValueError("calendar v2 PIT arithmetic differs")
    if payload["synthetic_golden_schedules"]["PIT_N_213"] != pit_schedule(
        n_returns=213, requested_folds=3,
        post_validation_embargo=0, **pit_kwargs
    ):
        raise ValueError("calendar v2 PIT golden schedule differs")
    if payload["synthetic_golden_schedules"]["strategic_N_208"] != strategic_schedule(
        n_returns=208, outer_folds=5,
        inner_post_validation_embargo=1,
        outer_post_validation_embargo=1, **strategic_kwargs
    ):
        raise ValueError("calendar v2 strategic golden schedule differs")
    envelopes = payload["feasible_envelopes"]
    if (
        envelopes.get("status") != "synthetic_parameter_regions_only_none_selected"
        or envelopes.get("selection_or_power_inference_permitted") is not False
        or [item.get("complete_folds") for item in envelopes.get("PIT_at_N_182", [])]
        != [2, 1]
        or [
            item.get("complete_outer_folds")
            for item in envelopes.get("strategic_at_N_182", [])
        ] != [2, 4]
    ):
        raise ValueError("calendar v2 feasible envelopes differ")
    if not _strict_equal(payload["authority"], EXPECTED_AUTHORITY):
        raise ValueError("calendar v2 authority differs")
    if any(payload["completion_state"].values()):
        raise ValueError("calendar v2 completion authority differs")
    return {
        "valid": True,
        "N_ceiling": 182,
        "strategic_complete_folds_at_N_182": 2,
        "strategic_minimum_N_for_five": 208,
        "PIT_complete_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_calendar_fold_contract_v2(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_calendar_fold_contract_v2(payload, repo_root=repo_root)
