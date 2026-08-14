"""Results-blind calendar and nested-fold contract v4."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json"
CANONICAL_SHA256 = "07a4101f299c5139020c82a099bba0bdd97f9ae9e91029adc2499b5385c1a797"

EXPECTED_BINDINGS = {
    "rejected_v3_contract": {
        "path": "docs/fund/stage3-stage4-calendar-fold-contract-v3-2026-08-07.json",
        "sha256": "0a7aa597081eba66d48d8baafd66c719cdde33b8b7616c93b7e84c4d5a635fe5",
        "role": "rejected_predecessor_not_authority",
    },
    "v3_independent_review": {
        "path": "docs/fund/stage3-stage4-calendar-fold-contract-v3-independent-review-2026-08-07.json",
        "sha256": "ae3d2fa73cd87caa4a123f249dcd80e23c889c1606ecef262d9d8849540364c9",
        "role": "binding_remediation_and_positive_arithmetic_authority",
    },
}

EXPECTED_SEMANTICS = {
    "intervals": {
        "domain": "every_generated_boundary_is_an_integer_in_[0,N]",
        "half_open": True,
        "partial_blocks_permitted": False,
        "invalid_boundary_policy": "raise_ValueError_without_clipping",
    },
    "freeze_before_holdout": {
        "required": True,
        "rule": "champion_freeze_boundary_must_be_at_or_before_first_holdout_return_cell",
        "development_return_cells_may_overlap_holdout": False,
    },
    "validation_reuse": {
        "before_reusable_boundary_permitted": False,
        "rule": "validation_may_enter_later_training_only_at_or_after_validation_end_plus_post_validation_embargo",
        "PIT_training_origin_cap_rule": "prior_validation_start_minus_horizon_plus_one",
        "generated_schedule_assertion": "every_later_training_return_cell_interval_is_disjoint_from_every_prior_nonreusable_validation_return_cell_interval",
    },
    "holdout_units": {
        "supported": ["forecast_origins", "return_months"],
        "substitution_permitted": False,
        "zero_forecast_origins_reserve_zero_return_cells": True,
    },
    "post_validation_embargo": {
        "effective": True,
        "distinct_from_pre_validation_gaps": True,
        "rule": "positive_embargo_moves_reusable_boundary_forward_by_exactly_its_length",
    },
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

EXPECTED_IDENTITY = {
    "schema_version": "4.0",
    "artifact": "stage3_stage4_calendar_fold_contract_v4",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "results_blind_return_cell_reuse_safe_successor_candidate_not_an_empirical_preregistration",
    "purpose": "replace_rejected_v3_with_return_cell_disjoint_reuse_and_exact_governance_identity",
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


def _interval(name: str, start: int, end: int, n_returns: int) -> list[int]:
    if not (0 <= start <= end <= n_returns):
        raise ValueError(f"{name} boundary outside [0,N]")
    return [start, end]


def _validate_generated_boundaries(value: Any, n_returns: int, path: str = "schedule") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            child = f"{path}.{key}"
            if key.endswith("_interval") or key.endswith("_domain") or key.endswith("_union"):
                if not (
                    isinstance(item, list)
                    and len(item) == 2
                    and all(type(boundary) is int for boundary in item)
                    and 0 <= item[0] <= item[1] <= n_returns
                ):
                    raise ValueError(f"{child} boundary outside [0,N]")
            elif key.endswith("_boundary") or key.endswith("_stop_exclusive"):
                if type(item) is not int or not 0 <= item <= n_returns:
                    raise ValueError(f"{child} boundary outside [0,N]")
            _validate_generated_boundaries(item, n_returns, child)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _validate_generated_boundaries(item, n_returns, f"{path}[{index}]")


def _overlap(left: list[int], right: list[int]) -> bool:
    return max(left[0], right[0]) < min(left[1], right[1])


def assert_pit_nonreusable_validation_disjoint(schedule: Mapping[str, Any]) -> None:
    """Reject any later PIT training cells that reuse an embargoed validation block."""
    folds = schedule.get("folds")
    if not isinstance(folds, list):
        raise ValueError("PIT schedule folds differ")
    for index, current in enumerate(folds):
        current_start = current["validation_origin_interval"][0]
        training = current["training_return_cell_interval"]
        for prior in folds[:index]:
            if prior["validation_reusable_at_boundary"] > current_start and _overlap(
                training, prior["validation_return_cell_union"]
            ):
                raise ValueError("PIT training overlaps prior nonreusable validation return cells")


def assert_strategic_nonreusable_validation_disjoint(schedule: Mapping[str, Any]) -> None:
    """Reject outer or nested training that reuses embargoed validation cells."""
    folds = schedule.get("folds")
    if not isinstance(folds, list):
        raise ValueError("strategic schedule folds differ")
    for index, current in enumerate(folds):
        current_start = current["outer_validation_return_interval"][0]
        training = current["outer_training_return_interval"]
        for prior in folds[:index]:
            if prior["outer_validation_reusable_at_boundary"] > current_start and _overlap(
                training, prior["outer_validation_return_interval"]
            ):
                raise ValueError("strategic training overlaps prior nonreusable validation return cells")
        inner = current["inner_schedule_recomputed_for_this_outer_fold"]
        for inner_index, inner_current in enumerate(inner):
            inner_start = inner_current["validation_return_interval"][0]
            estimation = inner_current["estimation_return_interval"]
            for inner_prior in inner[:inner_index]:
                if inner_prior["validation_reusable_at_boundary"] > inner_start and _overlap(
                    estimation, inner_prior["validation_return_interval"]
                ):
                    raise ValueError("strategic inner estimation overlaps prior nonreusable validation return cells")


def label_count(n_returns: int, horizon: int) -> int:
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    return max(0, n_returns - horizon + 1)


def holdout_layout(
    *, n_returns: int, horizon: int, quantity: int, unit: str
) -> dict[str, Any]:
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    quantity = _integer("quantity", quantity, 0)
    if unit not in {"forecast_origins", "return_months"}:
        raise ValueError("unit must be forecast_origins or return_months")
    origins = label_count(n_returns, horizon)
    capacity = origins if unit == "forecast_origins" else n_returns
    if quantity > capacity:
        result = {
            "unit": unit,
            "requested_quantity": quantity,
            "complete": False,
            "origin_interval": [0, origins],
            "return_cell_interval": [0, n_returns],
            "origin_count": origins,
            "return_cell_count": n_returns,
        }
    elif quantity == 0:
        result = {
            "unit": unit,
            "requested_quantity": 0,
            "complete": True,
            "origin_interval": [origins, origins],
            "return_cell_interval": [n_returns, n_returns],
            "origin_count": 0,
            "return_cell_count": 0,
        }
    elif unit == "forecast_origins":
        origin_start = origins - quantity
        result = {
            "unit": unit,
            "requested_quantity": quantity,
            "complete": True,
            "origin_interval": [origin_start, origins],
            "return_cell_interval": [origin_start, n_returns],
            "origin_count": quantity,
            "return_cell_count": n_returns - origin_start,
        }
    else:
        cell_start = n_returns - quantity
        origin_start = origins if quantity < horizon else min(origins, cell_start)
        result = {
            "unit": unit,
            "requested_quantity": quantity,
            "complete": True,
            "origin_interval": [origin_start, origins],
            "return_cell_interval": [cell_start, n_returns],
            "origin_count": origins - origin_start,
            "return_cell_count": quantity,
        }
    _validate_generated_boundaries(result, n_returns, "holdout")
    return result


def pit_first_validation_origin(
    *, minimum_mature_labels: int, horizon: int,
    label_overlap_purge: int = 0, publication_gap: int = 0,
) -> int:
    return (
        _integer("minimum_mature_labels", minimum_mature_labels, 1)
        + _integer("horizon", horizon, 1) - 1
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
    holdout_start = layout["return_cell_interval"][0]
    if not layout["complete"] or pre_holdout_seal > holdout_start:
        return 0
    first = pit_first_validation_origin(
        minimum_mature_labels=minimum_mature_labels, horizon=horizon,
        label_overlap_purge=label_overlap_purge, publication_gap=publication_gap,
    )
    development_stop = holdout_start - pre_holdout_seal - horizon + 1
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
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    validation_origins = _integer("validation_origins", validation_origins, 1)
    step_origins = _integer("step_origins", step_origins, 1)
    label_overlap_purge = _integer("label_overlap_purge", label_overlap_purge, 0)
    publication_gap = _integer("publication_gap", publication_gap, 0)
    embargo = _integer("post_validation_embargo", post_validation_embargo, 0)
    seal = _integer("pre_holdout_seal", pre_holdout_seal, 0)
    layout = holdout_layout(
        n_returns=n_returns, horizon=horizon, quantity=holdout_quantity, unit=holdout_unit
    )
    if not layout["complete"]:
        raise ValueError("requested PIT holdout is incomplete")
    holdout_start = layout["return_cell_interval"][0]
    if seal > holdout_start:
        raise ValueError("pre_holdout_seal boundary outside [0,N]")
    available = pit_fold_count(
        n_returns=n_returns, horizon=horizon,
        minimum_mature_labels=minimum_mature_labels,
        validation_origins=validation_origins, step_origins=step_origins,
        holdout_quantity=holdout_quantity, holdout_unit=holdout_unit,
        label_overlap_purge=label_overlap_purge, publication_gap=publication_gap,
        pre_holdout_seal=seal,
    )
    count = available if requested_folds is None else _integer("requested_folds", requested_folds, 0)
    if count > available:
        raise ValueError("requested PIT schedule has an incomplete block")
    first = pit_first_validation_origin(
        minimum_mature_labels=minimum_mature_labels, horizon=horizon,
        label_overlap_purge=label_overlap_purge, publication_gap=publication_gap,
    )
    folds: list[dict[str, Any]] = []
    for number in range(count):
        start = first + number * step_origins
        maturity_cutoff = start - label_overlap_purge - publication_gap
        train_stop = maturity_cutoff - horizon + 1
        if train_stop < 0:
            raise ValueError("training boundary outside [0,N]")
        for prior in folds:
            if prior["validation_reusable_at_boundary"] > start:
                prior_start = prior["validation_origin_interval"][0]
                train_stop = min(train_stop, max(0, prior_start - horizon + 1))
        end = start + validation_origins
        training_cell_stop = 0 if train_stop == 0 else train_stop + horizon - 1
        maturity = end + horizon - 1
        folds.append({
            "fold": number + 1,
            "training_origin_interval": _interval("training origins", 0, train_stop, n_returns),
            "training_return_cell_interval": _interval("training cells", 0, training_cell_stop, n_returns),
            "label_overlap_purge_interval": _interval("purge", maturity_cutoff, start - publication_gap, n_returns),
            "publication_gap_interval": _interval("publication gap", start - publication_gap, start, n_returns),
            "validation_origin_interval": _interval("validation origins", start, end, n_returns),
            "validation_return_cell_union": _interval("validation cells", start, maturity, n_returns),
            "post_validation_embargo_interval": _interval("embargo", maturity, maturity + embargo, n_returns),
            "validation_reusable_at_boundary": maturity + embargo,
        })
    freeze = holdout_start - seal
    result = {
        "return_cell_domain": [0, n_returns],
        "label_origin_domain": [0, label_count(n_returns, horizon)],
        "holdout": layout,
        "pre_holdout_seal_interval": _interval("pre-holdout seal", freeze, holdout_start, n_returns),
        "development_origin_stop_exclusive": max(0, freeze - horizon + 1),
        "folds": folds,
        "champion_freeze_boundary": freeze,
        "champion_freeze_precedes_any_holdout_return_cell": freeze <= holdout_start,
        "partial_blocks_used": False,
    }
    _validate_generated_boundaries(result, n_returns)
    if not result["champion_freeze_precedes_any_holdout_return_cell"]:
        raise ValueError("champion freeze occurs after holdout")
    if any(fold["validation_return_cell_union"][1] > freeze for fold in folds):
        raise ValueError("development overlaps sealed holdout")
    assert_pit_nonreusable_validation_disjoint(result)
    return result


def strategic_first_outer_start(
    *, effective_lookback: int, inner_folds: int, inner_validation: int,
    inner_label_overlap_purge: int, inner_publication_gap: int,
    outer_label_overlap_purge: int, outer_publication_gap: int,
) -> int:
    return (
        _integer("effective_lookback", effective_lookback, 1)
        + _integer("inner_label_overlap_purge", inner_label_overlap_purge, 0)
        + _integer("inner_publication_gap", inner_publication_gap, 0)
        + _integer("inner_folds", inner_folds, 1) * _integer("inner_validation", inner_validation, 1)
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
    holdout = _integer("holdout_return_months", holdout_return_months, 0)
    seal = _integer("pre_holdout_seal", pre_holdout_seal, 0)
    if holdout > n_returns or seal > n_returns - holdout:
        return 0
    first = strategic_first_outer_start(
        effective_lookback=effective_lookback, inner_folds=inner_folds,
        inner_validation=inner_validation,
        inner_label_overlap_purge=inner_label_overlap_purge,
        inner_publication_gap=inner_publication_gap,
        outer_label_overlap_purge=outer_label_overlap_purge,
        outer_publication_gap=outer_publication_gap,
    )
    numerator = n_returns - holdout - seal - first - outer_validation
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
    n_returns = _integer("n_returns", n_returns, 0)
    outer_folds = _integer("outer_folds", outer_folds, 1)
    inner_embargo = _integer("inner_post_validation_embargo", inner_post_validation_embargo, 0)
    outer_embargo = _integer("outer_post_validation_embargo", outer_post_validation_embargo, 0)
    holdout = _integer("holdout_return_months", holdout_return_months, 0)
    seal = _integer("pre_holdout_seal", pre_holdout_seal, 0)
    if holdout > n_returns:
        raise ValueError("holdout boundary outside [0,N]")
    holdout_start = n_returns - holdout
    if seal > holdout_start:
        raise ValueError("pre_holdout_seal boundary outside [0,N]")
    available = strategic_fold_count(
        n_returns=n_returns, effective_lookback=effective_lookback,
        inner_folds=inner_folds, inner_validation=inner_validation,
        outer_validation=outer_validation, outer_step=outer_step,
        holdout_return_months=holdout,
        inner_label_overlap_purge=inner_label_overlap_purge,
        inner_publication_gap=inner_publication_gap,
        outer_label_overlap_purge=outer_label_overlap_purge,
        outer_publication_gap=outer_publication_gap, pre_holdout_seal=seal,
    )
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
    folds: list[dict[str, Any]] = []
    for number in range(outer_folds):
        outer_start = first + number * outer_step
        gap_start = outer_start - outer_label_overlap_purge - outer_publication_gap
        training_stop = gap_start
        for prior in folds:
            if prior["outer_validation_reusable_at_boundary"] > outer_start:
                training_stop = min(training_stop, prior["outer_validation_return_interval"][0])
        inner_first = training_stop - inner_folds * inner_validation
        inner: list[dict[str, Any]] = []
        for index in range(inner_folds):
            start = inner_first + index * inner_validation
            nominal_stop = start - inner_label_overlap_purge - inner_publication_gap
            estimate_stop = nominal_stop
            for prior in inner:
                if prior["validation_reusable_at_boundary"] > start:
                    estimate_stop = min(estimate_stop, prior["validation_return_interval"][0])
            end = start + inner_validation
            inner.append({
                "fold": index + 1,
                "estimation_return_interval": _interval("inner estimation", 0, estimate_stop, n_returns),
                "label_overlap_purge_interval": _interval("inner purge", nominal_stop, start - inner_publication_gap, n_returns),
                "publication_gap_interval": _interval("inner publication", start - inner_publication_gap, start, n_returns),
                "validation_return_interval": _interval("inner validation", start, end, n_returns),
                "post_validation_embargo_interval": _interval("inner embargo", end, end + inner_embargo, n_returns),
                "validation_reusable_at_boundary": end + inner_embargo,
            })
        outer_end = outer_start + outer_validation
        folds.append({
            "fold": number + 1,
            "outer_training_return_interval": _interval("outer training", 0, training_stop, n_returns),
            "inner_schedule_recomputed_for_this_outer_fold": inner,
            "outer_label_overlap_purge_interval": _interval("outer purge", gap_start, outer_start - outer_publication_gap, n_returns),
            "outer_publication_gap_interval": _interval("outer publication", outer_start - outer_publication_gap, outer_start, n_returns),
            "outer_validation_return_interval": _interval("outer validation", outer_start, outer_end, n_returns),
            "outer_post_validation_embargo_interval": _interval("outer embargo", outer_end, outer_end + outer_embargo, n_returns),
            "outer_validation_reusable_at_boundary": outer_end + outer_embargo,
        })
    freeze = holdout_start - seal
    result = {
        "return_cell_domain": [0, n_returns],
        "folds": folds,
        "pre_holdout_seal_interval": _interval("pre-holdout seal", freeze, holdout_start, n_returns),
        "champion_freeze_boundary": freeze,
        "holdout_return_cell_interval": _interval("holdout", holdout_start, n_returns, n_returns),
        "champion_freeze_precedes_any_holdout_return_cell": freeze <= holdout_start,
        "partial_blocks_used": False,
    }
    _validate_generated_boundaries(result, n_returns)
    if not result["champion_freeze_precedes_any_holdout_return_cell"]:
        raise ValueError("champion freeze occurs after holdout")
    if any(fold["outer_validation_return_interval"][1] > freeze for fold in folds):
        raise ValueError("development overlaps sealed holdout")
    assert_strategic_nonreusable_validation_disjoint(result)
    return result


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(a, e) for a, e in zip(actual, expected))
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not _strict_equal(bindings, EXPECTED_BINDINGS):
        raise ValueError("calendar v4 binding registry differs")
    root = repo_root.resolve()
    for binding in EXPECTED_BINDINGS.values():
        relative = Path(binding["path"])
        path = repo_root / relative
        if (
            relative.is_absolute() or ".." in relative.parts or path.is_symlink()
            or root not in path.resolve().parents or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("calendar v4 binding is missing or changed")


def validate_calendar_fold_contract_v4(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status",
        "purpose", "bindings", "research_boundary", "semantic_contract",
        "positive_arithmetic", "completion_state", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar v4 fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar v4 differs from canonical content")
    if not _strict_equal(
        {key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY
    ):
        raise ValueError("calendar v4 identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    if not _strict_equal(payload["semantic_contract"], EXPECTED_SEMANTICS):
        raise ValueError("calendar v4 semantic contract differs")
    boundary = payload["research_boundary"]
    expected_boundary = {
        "inputs_used": ["bound_methodology_and_review_files", "synthetic_nonnegative_integer_indices"],
        "observation_values_accessed": False,
        "return_values_computed": False,
        "database_rows_accessed": False,
        "provider_endpoints_accessed": False,
        "quarantined_results_accessed": False,
    }
    if not _strict_equal(boundary, expected_boundary):
        raise ValueError("calendar v4 research boundary differs")
    arithmetic = payload["positive_arithmetic"]
    expected_arithmetic = {
        "N_182": {"strategic_complete_outer_folds": 2, "PIT_complete_outer_folds": 0},
        "N_208": {
            "strategic_complete_outer_folds": 5,
            "status": "provisional_declared_gap_mapping_not_future_design_authority",
            "mapping": "one_month_purge_plus_one_month_pre_validation_publication_gap",
        },
        "N_213": {"PIT_complete_outer_folds": 3},
        "strategic_design_rejected": True,
        "PIT_design_rejected": True,
    }
    if not _strict_equal(arithmetic, expected_arithmetic):
        raise ValueError("calendar v4 positive arithmetic differs")
    pit = {
        "horizon": 12, "minimum_mature_labels": 120, "validation_origins": 12,
        "step_origins": 12, "holdout_quantity": 24, "holdout_unit": "forecast_origins",
        "label_overlap_purge": 0, "publication_gap": 0, "pre_holdout_seal": 0,
    }
    strategic = {
        "effective_lookback": 84, "inner_folds": 2, "inner_validation": 12,
        "outer_validation": 12, "outer_step": 12, "holdout_return_months": 36,
        "inner_label_overlap_purge": 1, "inner_publication_gap": 1,
        "outer_label_overlap_purge": 1, "outer_publication_gap": 1,
        "pre_holdout_seal": 0,
    }
    if (
        pit_fold_count(n_returns=182, **pit) != 0
        or pit_minimum_n(folds=3, **pit) != 213
        or strategic_fold_count(n_returns=182, **strategic) != 2
        or strategic_minimum_n(outer_folds=5, **strategic) != 208
    ):
        raise ValueError("calendar v4 executable arithmetic differs")
    if not _strict_equal(payload["authority"], EXPECTED_AUTHORITY):
        raise ValueError("calendar v4 authority differs")
    if not isinstance(payload["completion_state"], Mapping) or set(payload["completion_state"]) != {
        "accepted_as_empirical_preregistration", "date_only_eligibility_proven",
        "independent_v4_review_passed", "owner_acceptance_recorded", "winner_exists",
    } or any(value is not False for value in payload["completion_state"].values()):
        raise ValueError("calendar v4 completion state differs")
    return {
        "valid": True,
        "N_ceiling": 182,
        "strategic_complete_folds_at_N_182": 2,
        "strategic_minimum_N_for_five_provisional": 208,
        "PIT_complete_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_calendar_fold_contract_v4(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_calendar_fold_contract_v4(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )
