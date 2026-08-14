"""Fail-closed validator for the additive calendar-fold contract review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage3-stage4-calendar-fold-contract-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "dfc1431dde742333a9821526d9661e32a591dbf655c2b0232c4d0c205fe2c6a0"

EXPECTED_BINDINGS = {
    "calendar_fold_candidate": (
        "docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json",
        "7c33fbaa1ca3619e235e7f61d1e314756b5b987cd62e317435f2f311de308529",
        "reviewed_candidate_unchanged",
    ),
    "calendar_fold_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract.py",
        "ea3737b7df39e7d2a11433b6cb33539714d5ede880fa00d3e49ee8383faab924",
        "reviewed_candidate_arithmetic_and_validator_unchanged",
    ),
    "calendar_fold_tests": (
        "services/api/tests/test_calendar_fold_contract.py",
        "6d4934baba4dd65ba4c90f7bc1f738b5b9bb8fe5ac6b36985e6f9d8e31976218",
        "reviewed_candidate_tests_unchanged",
    ),
    "date_only_ceiling": (
        "docs/fund/stage3-stage4-date-only-eligibility-ceiling-2026-08-07.json",
        "7c106a9f050d650c40c10a1d92514beb55ce7ef70c72986563445e9ee768c3cf",
        "bound_metadata_only_N_182_upper_ceiling",
    ),
    "rejected_PIT_v4_design": (
        "docs/fund/stage3-pit-v4-continuous-forecast-design-2026-08-07.json",
        "78451fed8b5296eb63faaace792234b0ef93d99ab9ab0c59d5f63ec603f9e3aa",
        "bound_rejected_12_month_label_and_24_month_holdout_design",
    ),
    "rejected_strategic_v2_design": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-2026-08-07.json",
        "c880f8e08b0f6be7a9ffd171652f9b8ac18d62f60e7324fb0bd800a682e0ff6e",
        "bound_rejected_nested_design_with_declared_nonzero_gaps",
    ),
}

REQUIRED_GATES = {
    "strict_underlying_return_cell_holdout_isolation",
    "champion_frozen_before_first_holdout_forecast",
    "exact_holdout_unit_and_date_boundary_contract",
    "distinct_purge_publication_delay_embargo_and_holdout_semantics",
    "declared_nonzero_strategic_gap_arithmetic",
    "per_outer_fold_complete_inner_schedule",
    "prior_outer_validation_reuse_rule",
    "date_only_series_and_FX_eligibility_manifest",
    "synthetic_off_by_one_and_overlap_mutation_tests",
    "minimum_history_and_power_gate_recomputed_after_all_exclusions",
    "new_independent_calendar_statistical_and_code_review",
    "owner_acceptance_after_results_blind_remediation",
}

EXPECTED_AUTHORITY = {
    "candidate_mutation_authorized": False,
    "source_value_access_authorized": False,
    "outcome_access_authorized": False,
    "calibration_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "winner_selection_authorized": False,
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


def _integer(name: str, value: int, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def strict_holdout_fold_count(
    *, n_returns: int, horizon: int, minimum_mature_labels: int,
    validation: int, step: int, holdout_origins: int, purge: int = 0,
    embargo: int = 0,
) -> int:
    """Count folds whose underlying label cells end before the holdout starts."""
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    minimum_mature_labels = _integer("minimum_mature_labels", minimum_mature_labels, 1)
    validation = _integer("validation", validation, 1)
    step = _integer("step", step, 1)
    holdout_origins = _integer("holdout_origins", holdout_origins, 0)
    purge = _integer("purge", purge, 0)
    embargo = _integer("embargo", embargo, 0)
    origins = max(0, n_returns - horizon + 1)
    holdout_start = origins - holdout_origins
    isolated_development_stop = holdout_start - (horizon - 1)
    first = minimum_mature_labels + horizon - 1 + purge + embargo
    numerator = isolated_development_stop - first - validation
    return 0 if numerator < 0 else 1 + numerator // step


def strict_holdout_minimum_n(
    *, horizon: int, minimum_mature_labels: int, validation: int,
    step: int, holdout_origins: int, folds: int, purge: int = 0,
    embargo: int = 0,
) -> int:
    horizon = _integer("horizon", horizon, 1)
    minimum_mature_labels = _integer("minimum_mature_labels", minimum_mature_labels, 1)
    validation = _integer("validation", validation, 1)
    step = _integer("step", step, 1)
    holdout_origins = _integer("holdout_origins", holdout_origins, 0)
    folds = _integer("folds", folds, 1)
    purge = _integer("purge", purge, 0)
    embargo = _integer("embargo", embargo, 0)
    return (
        minimum_mature_labels + purge + embargo + validation
        + (folds - 1) * step + holdout_origins + 3 * (horizon - 1)
    )


def strategic_declared_gap_fold_count(
    *, n_returns: int, lookback: int, inner_folds: int, inner_validation: int,
    outer_validation: int, outer_step: int, holdout: int, inner_purge: int,
    inner_embargo: int, outer_purge: int, outer_embargo: int,
) -> int:
    n_returns = _integer("n_returns", n_returns, 0)
    lookback = _integer("lookback", lookback, 1)
    inner_folds = _integer("inner_folds", inner_folds, 1)
    inner_validation = _integer("inner_validation", inner_validation, 1)
    outer_validation = _integer("outer_validation", outer_validation, 1)
    outer_step = _integer("outer_step", outer_step, 1)
    holdout = _integer("holdout", holdout, 0)
    inner_purge = _integer("inner_purge", inner_purge, 0)
    inner_embargo = _integer("inner_embargo", inner_embargo, 0)
    outer_purge = _integer("outer_purge", outer_purge, 0)
    outer_embargo = _integer("outer_embargo", outer_embargo, 0)
    first = (
        lookback + inner_purge + inner_embargo + inner_folds * inner_validation
        + outer_purge + outer_embargo
    )
    numerator = n_returns - holdout - first - outer_validation
    return 0 if numerator < 0 else 1 + numerator // outer_step


def strategic_declared_gap_minimum_n(
    *, lookback: int, inner_folds: int, inner_validation: int, outer_folds: int,
    outer_validation: int, outer_step: int, holdout: int, inner_purge: int,
    inner_embargo: int, outer_purge: int, outer_embargo: int,
) -> int:
    outer_folds = _integer("outer_folds", outer_folds, 1)
    return (
        _integer("lookback", lookback, 1)
        + _integer("inner_purge", inner_purge, 0)
        + _integer("inner_embargo", inner_embargo, 0)
        + _integer("inner_folds", inner_folds, 1)
        * _integer("inner_validation", inner_validation, 1)
        + _integer("outer_purge", outer_purge, 0)
        + _integer("outer_embargo", outer_embargo, 0)
        + _integer("outer_validation", outer_validation, 1)
        + (outer_folds - 1) * _integer("outer_step", outer_step, 1)
        + _integer("holdout", holdout, 0)
    )


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("calendar review binding registry differs")
    root = repo_root.resolve()
    for key, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        if not _strict_equal(bindings[key], expected):
            raise ValueError("calendar review binding identity differs")
        relative = Path(expected_path)
        path = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in path.resolve().parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha
        ):
            raise ValueError("calendar review binding is missing or changed")


def validate_calendar_fold_contract_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer",
        "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "verdict", "rederived_arithmetic", "findings", "required_successor_gates",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_stage4_calendar_fold_contract_independent_review",
        "as_of_date": "2026-08-07",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer": "independent_codex_calendar_and_holdout_reviewer",
        "status": "independent_review_complete_calendar_contract_rejected_successor_required",
        "additive_review_only": True,
    }
    if not _strict_equal({key: payload[key] for key in identity}, identity):
        raise ValueError("calendar review identity differs")
    _validate_bindings(payload["bindings"], repo_root)

    boundary = payload["review_boundary"]
    forbidden = {
        "observation_values_accessed", "return_values_computed", "database_rows_accessed",
        "provider_series_values_fetched", "provider_value_endpoints_queried",
        "quarantined_results_accessed", "calibration_or_empirical_backtest_run",
        "candidate_files_edited",
    }
    if any(boundary.get(key) is not False for key in forbidden):
        raise ValueError("calendar review no-value-access boundary differs")
    if boundary.get("synthetic_integer_schedule_arithmetic_performed") is not True:
        raise ValueError("calendar review synthetic arithmetic disclosure differs")

    verdict = payload["verdict"]
    expected_verdict = {
        "calendar_contract_accepted_as_authoritative": False,
        "candidate_may_remain_as_rejected_results_blind_scaffold": True,
        "PIT_v4_rejection_preserved": True,
        "strategic_v2_rejection_preserved": True,
        "outcome_access_accepted": False,
        "required_disposition": (
            "replace_with_a_holdout_isolated_successor_and_obtain_new_independent_review_"
            "before_any_value_access"
        ),
    }
    if not _strict_equal(verdict, expected_verdict):
        raise ValueError("calendar review rejection verdict differs")

    arithmetic = payload["rederived_arithmetic"]
    if set(arithmetic) != {"PIT_strict_holdout", "strategic_declared_gaps", "holdout_unit"}:
        raise ValueError("calendar review arithmetic fields differ")
    pit = arithmetic["PIT_strict_holdout"]
    pit_inputs = pit["inputs"]
    pit_kwargs = {
        "horizon": pit_inputs["H"],
        "minimum_mature_labels": pit_inputs["R"],
        "validation": pit_inputs["V"],
        "step": pit_inputs["S"],
        "holdout_origins": pit_inputs["Q_holdout_origins"],
        "purge": pit_inputs["P"],
        "embargo": pit_inputs["E"],
    }
    expected_pit = {
        182: 0,
        202: 2,
        212: 2,
        213: 3,
    }
    for n_returns, expected_count in expected_pit.items():
        key = f"strict_complete_outer_folds_at_N_{n_returns}"
        if pit.get(key) != expected_count or strict_holdout_fold_count(
            n_returns=n_returns, **pit_kwargs
        ) != expected_count:
            raise ValueError("calendar review strict PIT fold arithmetic differs")
    if (
        pit_inputs != {
            "N": 182, "H": 12, "R": 120, "P": 0, "E": 0, "V": 12,
            "S": 12, "Q_holdout_origins": 24, "K_required": 3,
        }
        or pit["label_origin_count_M"] != 171
        or pit["holdout_first_origin"] != 147
        or pit["first_development_test_origin"] != 131
        or pit["candidate_last_development_origin"] != 142
        or pit["candidate_last_development_label_maturity"] != 154
        or pit["first_holdout_label_maturity"] != 159
        or pit["shared_return_cells_between_last_development_and_first_holdout_labels"] != 7
        or pit["strict_development_origin_stop_exclusive"] != 136
        or pit["strict_minimum_N_for_three_folds"] != strict_holdout_minimum_n(
            folds=3, **pit_kwargs
        )
        or pit["strict_minimum_formula"]
        != "N_min=R+P+E+V+(K-1)*S+Q+3*(H-1)"
        or pit["candidate_202_minimum_accepted"] is not False
    ):
        raise ValueError("calendar review strict PIT findings differ")

    strategic = arithmetic["strategic_declared_gaps"]
    strategic_inputs = strategic["inputs"]
    strategic_kwargs = {
        "lookback": strategic_inputs["L"],
        "inner_folds": strategic_inputs["K_inner"],
        "inner_validation": strategic_inputs["V_inner"],
        "outer_validation": strategic_inputs["V_outer"],
        "outer_step": strategic_inputs["S_outer"],
        "holdout": strategic_inputs["Q_holdout"],
        "inner_purge": strategic_inputs["P_inner"],
        "inner_embargo": strategic_inputs["E_inner"],
        "outer_purge": strategic_inputs["P_outer"],
        "outer_embargo": strategic_inputs["E_outer"],
    }
    if (
        strategic_inputs != {
            "N": 182, "L": 84, "K_inner": 2, "V_inner": 12,
            "P_inner": 1, "E_inner": 1, "K_outer_required": 5,
            "V_outer": 12, "S_outer": 12, "P_outer": 1, "E_outer": 1,
            "Q_holdout": 36,
        }
        or strategic["first_outer_validation_start"] != 112
        or strategic["complete_outer_folds_at_N_182"] != 2
        or strategic_declared_gap_fold_count(n_returns=182, **strategic_kwargs) != 2
        or strategic["minimum_N_for_five_outer_folds"]
        != strategic_declared_gap_minimum_n(outer_folds=5, **strategic_kwargs)
        or strategic["minimum_N_for_five_outer_folds"] != 208
        or strategic["candidate_zero_gap_204_minimum_is_only_a_lower_bound"] is not True
        or strategic["declared_design_feasible_at_N_182"] is not False
    ):
        raise ValueError("calendar review declared strategic gap arithmetic differs")

    unit = arithmetic["holdout_unit"]
    expected_unit = {
        "declared_PIT_holdout_months": 24,
        "candidate_interpretation_holdout_origins": 24,
        "return_cells_spanned_by_24_overlapping_12_month_origins": 35,
        "fully_contained_12_month_origins_in_24_return_cells": 13,
        "unit_semantics_resolved": False,
    }
    if not _strict_equal(unit, expected_unit):
        raise ValueError("calendar review holdout unit finding differs")

    findings = payload["findings"]
    expected_ids = [
        "critical_PIT_holdout_label_overlap",
        "high_strategic_declared_gaps_omitted",
        "high_embargo_semantics_conflated",
        "high_per_outer_nesting_not_materialized",
        "high_holdout_unit_ambiguous",
        "medium_tests_validate_weaker_contract",
    ]
    expected_severities = ["critical", "high", "high", "high", "high", "medium"]
    if (
        not isinstance(findings, list)
        or [finding.get("finding_id") for finding in findings] != expected_ids
        or [finding.get("severity") for finding in findings] != expected_severities
        or any(set(finding) != {
            "finding_id", "severity", "finding", "consequence", "required_remediation"
        } for finding in findings)
    ):
        raise ValueError("calendar review ranked findings differ")

    gates = payload["required_successor_gates"]
    if (
        not isinstance(gates, Mapping)
        or set(gates) != REQUIRED_GATES
        or any(value != "required_unmet" for value in gates.values())
    ):
        raise ValueError("calendar review successor gates differ")
    if not _strict_equal(payload["preserved_authority"], EXPECTED_AUTHORITY):
        raise ValueError("calendar review authority differs")
    return {
        "valid": True,
        "verdict": "calendar_contract_rejected",
        "critical_findings": 1,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N": 208,
        "successor_gates_unmet": len(REQUIRED_GATES),
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_calendar_fold_contract_review(
    path: Path = DEFAULT_PATH,
) -> dict[str, Any]:
    return validate_calendar_fold_contract_review(json.loads(path.read_text(encoding="utf-8")))
