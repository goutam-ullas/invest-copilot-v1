"""Results-blind calendar-index and nested-fold feasibility contract."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json"
CANONICAL_SHA256 = "14b62d4d66677550cd0f01d6772ca798bc15e0d53d7825db401a823ca29e0375"

EXPECTED_BINDINGS = {
    "date_only_eligibility_ceiling": (
        "docs/fund/stage3-stage4-date-only-eligibility-ceiling-2026-08-07.json",
        "7c106a9f050d650c40c10a1d92514beb55ce7ef70c72986563445e9ee768c3cf",
        "bound_N_182_metadata_only_upper_ceiling",
    ),
    "date_only_eligibility_validator": (
        "services/api/app/fund_policy/date_only_eligibility.py",
        "a478032fda9757666eb79250711fcd80d34d92043a4a67f02898bbc105fbf536",
        "reviewed_fail_closed_ceiling_validator",
    ),
    "strategic_v2_independent_review": (
        "docs/fund/"
        "stage4-strategic-allocation-tournament-prereg-v2-independent-review-2026-08-07.json",
        "ef0192b026f4b73cbee23b9f23e2e8081978422b710239125fbed83b01ce88e5",
        "bound_results_blind_rejection_and_nested_feasibility_requirements",
    ),
    "strategic_v2_review_validator": (
        "services/api/app/fund_policy/strategic_tournament_v2_review.py",
        "9d446f92cd953f8b59639e78ef68cc90f1dd88dc7b9f690085dd30b0db4d3779",
        "reviewed_fail_closed_strategic_review_validator",
    ),
    "pit_v4_independent_review": (
        "docs/fund/stage3-pit-v4-continuous-forecast-independent-review-2026-08-07.json",
        "01076044090f0d921c607c24fe390ab0f4878f7bc083f62a1ed79f9d75a8ca86",
        "bound_results_blind_rejection_and_label_maturity_requirements",
    ),
    "pit_v4_review_validator": (
        "services/api/app/fund_policy/pit_v4_design_review.py",
        "17e4fc020b1b6ae9bd7579c7f5164b4141f155837cac1fb17864e8612b5624aa",
        "reviewed_fail_closed_PIT_review_validator",
    ),
}

EXPECTED_AUTHORITY = {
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


def _integer(name: str, value: int, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def label_count(n_returns: int, horizon: int) -> int:
    n_returns = _integer("n_returns", n_returns, 0)
    horizon = _integer("horizon", horizon, 1)
    return max(0, n_returns - horizon + 1)


def generic_first_test_origin(
    *, minimum_mature_labels: int, horizon: int, purge: int = 0, embargo: int = 0
) -> int:
    minimum_mature_labels = _integer("minimum_mature_labels", minimum_mature_labels, 1)
    horizon = _integer("horizon", horizon, 1)
    purge = _integer("purge", purge, 0)
    embargo = _integer("embargo", embargo, 0)
    return minimum_mature_labels + horizon - 1 + purge + embargo


def generic_fold_count(
    *,
    n_returns: int,
    horizon: int,
    minimum_mature_labels: int,
    validation: int,
    step: int,
    holdout: int,
    purge: int = 0,
    embargo: int = 0,
) -> int:
    validation = _integer("validation", validation, 1)
    step = _integer("step", step, 1)
    holdout = _integer("holdout", holdout, 0)
    origins = label_count(n_returns, horizon)
    first = generic_first_test_origin(
        minimum_mature_labels=minimum_mature_labels,
        horizon=horizon,
        purge=purge,
        embargo=embargo,
    )
    numerator = origins - holdout - first - validation
    return 0 if numerator < 0 else 1 + numerator // step


def generic_minimum_n(
    *,
    horizon: int,
    minimum_mature_labels: int,
    validation: int,
    step: int,
    holdout: int,
    folds: int,
    purge: int = 0,
    embargo: int = 0,
) -> int:
    horizon = _integer("horizon", horizon, 1)
    minimum_mature_labels = _integer("minimum_mature_labels", minimum_mature_labels, 1)
    validation = _integer("validation", validation, 1)
    step = _integer("step", step, 1)
    holdout = _integer("holdout", holdout, 0)
    folds = _integer("folds", folds, 1)
    purge = _integer("purge", purge, 0)
    embargo = _integer("embargo", embargo, 0)
    return (
        minimum_mature_labels
        + purge
        + embargo
        + validation
        + (folds - 1) * step
        + holdout
        + 2 * (horizon - 1)
    )


def generic_schedule(
    *,
    n_returns: int,
    horizon: int,
    minimum_mature_labels: int,
    validation: int,
    step: int,
    holdout: int,
    purge: int = 0,
    embargo: int = 0,
) -> dict[str, Any]:
    count = generic_fold_count(
        n_returns=n_returns,
        horizon=horizon,
        minimum_mature_labels=minimum_mature_labels,
        validation=validation,
        step=step,
        holdout=holdout,
        purge=purge,
        embargo=embargo,
    )
    origins = label_count(n_returns, horizon)
    development_stop = max(0, origins - holdout)
    first = generic_first_test_origin(
        minimum_mature_labels=minimum_mature_labels,
        horizon=horizon,
        purge=purge,
        embargo=embargo,
    )
    folds = []
    for fold_number in range(count):
        test_start = first + fold_number * step
        maturity_cutoff = test_start - purge - embargo
        training_stop = max(0, maturity_cutoff - horizon + 1)
        folds.append(
            {
                "training_origin_interval": [0, training_stop],
                "latest_training_label_maturity": maturity_cutoff,
                "purge_interval": [maturity_cutoff, test_start - embargo],
                "embargo_interval": [test_start - embargo, test_start],
                "validation_origin_interval": [test_start, test_start + validation],
            }
        )
    used_stop = first if not folds else folds[-1]["validation_origin_interval"][1]
    return {
        "label_origin_domain": [0, origins],
        "development_origin_domain": [0, development_stop],
        "first_test_origin": first,
        "folds": folds,
        "unused_development_origin_interval": [used_stop, development_stop],
        "holdout_origin_interval": [development_stop, origins],
    }


def nested_strategic_first_outer_start(
    *,
    lookback: int,
    inner_folds: int,
    inner_validation: int,
    inner_purge: int = 0,
    inner_embargo: int = 0,
    outer_purge: int = 0,
    outer_embargo: int = 0,
) -> int:
    lookback = _integer("lookback", lookback, 1)
    inner_folds = _integer("inner_folds", inner_folds, 1)
    inner_validation = _integer("inner_validation", inner_validation, 1)
    inner_purge = _integer("inner_purge", inner_purge, 0)
    inner_embargo = _integer("inner_embargo", inner_embargo, 0)
    outer_purge = _integer("outer_purge", outer_purge, 0)
    outer_embargo = _integer("outer_embargo", outer_embargo, 0)
    return (
        lookback
        + inner_purge
        + inner_embargo
        + inner_folds * inner_validation
        + outer_purge
        + outer_embargo
    )


def nested_strategic_fold_count(
    *,
    n_returns: int,
    lookback: int,
    inner_folds: int,
    inner_validation: int,
    outer_validation: int,
    outer_step: int,
    holdout: int,
    inner_purge: int = 0,
    inner_embargo: int = 0,
    outer_purge: int = 0,
    outer_embargo: int = 0,
) -> int:
    n_returns = _integer("n_returns", n_returns, 0)
    outer_validation = _integer("outer_validation", outer_validation, 1)
    outer_step = _integer("outer_step", outer_step, 1)
    holdout = _integer("holdout", holdout, 0)
    first = nested_strategic_first_outer_start(
        lookback=lookback,
        inner_folds=inner_folds,
        inner_validation=inner_validation,
        inner_purge=inner_purge,
        inner_embargo=inner_embargo,
        outer_purge=outer_purge,
        outer_embargo=outer_embargo,
    )
    numerator = n_returns - holdout - first - outer_validation
    return 0 if numerator < 0 else 1 + numerator // outer_step


def nested_strategic_minimum_n(
    *,
    lookback: int,
    inner_folds: int,
    inner_validation: int,
    outer_folds: int,
    outer_validation: int,
    outer_step: int,
    holdout: int,
    inner_purge: int = 0,
    inner_embargo: int = 0,
    outer_purge: int = 0,
    outer_embargo: int = 0,
) -> int:
    outer_folds = _integer("outer_folds", outer_folds, 1)
    outer_validation = _integer("outer_validation", outer_validation, 1)
    outer_step = _integer("outer_step", outer_step, 1)
    holdout = _integer("holdout", holdout, 0)
    return (
        nested_strategic_first_outer_start(
            lookback=lookback,
            inner_folds=inner_folds,
            inner_validation=inner_validation,
            inner_purge=inner_purge,
            inner_embargo=inner_embargo,
            outer_purge=outer_purge,
            outer_embargo=outer_embargo,
        )
        + outer_validation
        + (outer_folds - 1) * outer_step
        + holdout
    )


def nested_strategic_schedule(
    *,
    n_returns: int,
    lookback: int,
    inner_folds: int,
    inner_validation: int,
    outer_folds: int,
    outer_validation: int,
    outer_step: int,
    holdout: int,
    inner_purge: int = 0,
    inner_embargo: int = 0,
    outer_purge: int = 0,
    outer_embargo: int = 0,
) -> dict[str, Any]:
    n_returns = _integer("n_returns", n_returns, 0)
    outer_folds = _integer("outer_folds", outer_folds, 1)
    outer_validation = _integer("outer_validation", outer_validation, 1)
    outer_step = _integer("outer_step", outer_step, 1)
    holdout = _integer("holdout", holdout, 0)
    inner_start = (
        _integer("lookback", lookback, 1)
        + _integer("inner_purge", inner_purge, 0)
        + _integer("inner_embargo", inner_embargo, 0)
    )
    _integer("inner_folds", inner_folds, 1)
    _integer("inner_validation", inner_validation, 1)
    first_outer = nested_strategic_first_outer_start(
        lookback=lookback,
        inner_folds=inner_folds,
        inner_validation=inner_validation,
        inner_purge=inner_purge,
        inner_embargo=inner_embargo,
        outer_purge=outer_purge,
        outer_embargo=outer_embargo,
    )
    required_n = nested_strategic_minimum_n(
        lookback=lookback,
        inner_folds=inner_folds,
        inner_validation=inner_validation,
        outer_folds=outer_folds,
        outer_validation=outer_validation,
        outer_step=outer_step,
        holdout=holdout,
        inner_purge=inner_purge,
        inner_embargo=inner_embargo,
        outer_purge=outer_purge,
        outer_embargo=outer_embargo,
    )
    if n_returns < required_n:
        raise ValueError("n_returns cannot contain the requested complete nested schedule")
    inner = []
    for fold_number in range(inner_folds):
        validation_start = inner_start + fold_number * inner_validation
        estimation_stop = validation_start - inner_purge - inner_embargo
        inner.append(
            {
                "estimation_return_interval": [0, estimation_stop],
                "inner_gap_interval": [estimation_stop, validation_start],
                "inner_validation_interval": [
                    validation_start,
                    validation_start + inner_validation,
                ],
            }
        )
    outer_gap_start = first_outer - outer_purge - outer_embargo
    outer_intervals = [
        [
            first_outer + fold_number * outer_step,
            first_outer + fold_number * outer_step + outer_validation,
        ]
        for fold_number in range(outer_folds)
    ]
    holdout_start = n_returns - holdout
    return {
        "first_outer_training_inner_folds": inner,
        "outer_gap_interval": [outer_gap_start, first_outer],
        "outer_validation_intervals": outer_intervals,
        "holdout_interval": [holdout_start, n_returns],
        "minimum_N": required_n,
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
        raise ValueError("calendar fold binding registry differs")
    root = repo_root.resolve()
    for key, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        if not _strict_equal(bindings[key], expected):
            raise ValueError("calendar fold binding identity differs")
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
            raise ValueError("calendar fold binding is missing or changed")


def validate_calendar_fold_contract(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "bindings", "research_boundary", "monthly_index_semantics", "fold_count_formulas",
        "N_182_assessments", "feasible_design_envelopes", "synthetic_golden_schedules",
        "completion_state", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar fold contract fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar fold contract differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_stage4_calendar_fold_contract",
        "as_of_date": "2026-08-07",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": (
            "results_blind_calendar_and_nested_fold_feasibility_contract_"
            "not_a_preregistration_or_tournament_result"
        ),
        "purpose": (
            "freeze_month_index_label_maturity_purge_embargo_and_fold_count_"
            "arithmetic_before_any_observation_access"
        ),
    }
    if not _strict_equal({key: payload[key] for key in identity}, identity):
        raise ValueError("calendar fold contract identity differs")
    _validate_bindings(payload["bindings"], repo_root)

    boundary = payload["research_boundary"]
    forbidden = {
        "observation_values_accessed", "return_values_computed", "database_rows_accessed",
        "provider_series_values_fetched", "quarantined_results_accessed", "calibration_run",
        "tournament_run", "winner_selected",
    }
    if set(boundary) != {"inputs_used", *forbidden} or any(
        boundary[key] is not False for key in forbidden
    ):
        raise ValueError("calendar fold research boundary differs")

    semantics = payload["monthly_index_semantics"]
    if (
        set(semantics) != {
            "return_cell_domain", "forward_label_domain", "forward_label_interval",
            "label_count_formula", "known_by_rule", "purge_placement", "embargo_placement",
            "training_origin_stop_formula", "test_block", "partial_block_rule", "boundary_rule",
        }
        or semantics["label_count_formula"] != "M(N,H)=max(0,N-H+1)"
        or semantics["known_by_rule"]
        != "a_training_label_at_origin_o_is_admissible_for_test_origin_T_only_if_o+H<=T-P-E"
        or semantics["partial_block_rule"] != "partial_validation_and_holdout_blocks_are_forbidden"
        or semantics["boundary_rule"] != "touching_half_open_intervals_do_not_overlap"
    ):
        raise ValueError("calendar fold index semantics differ")

    formulas = payload["fold_count_formulas"]
    if (
        set(formulas) != {"generic_non_nested_expanding", "nested_one_month_strategic"}
        or formulas["generic_non_nested_expanding"]["complete_outer_fold_count"]
        != "K=max(0,1+floor((D-T0-V)/S))"
        or formulas["generic_non_nested_expanding"]["minimum_N_for_K_folds"]
        != "N_min=R+P+E+V+(K-1)*S+Q+2*(H-1)"
        or formulas["nested_one_month_strategic"]["minimum_N_for_K_outer_folds"]
        != "N_min=L+P_inner+E_inner+K_inner*V_inner+P_outer+E_outer+V_outer+(K_outer-1)*S_outer+Q"
    ):
        raise ValueError("calendar fold formulas differ")

    assessments = payload["N_182_assessments"]
    if set(assessments) != {"ceiling_is_not_eligibility", "strategic_v2", "pit_v4"}:
        raise ValueError("N=182 feasibility assessment fields differ")
    strategic = assessments["strategic_v2"]
    pit = assessments["pit_v4"]
    if (
        strategic["inputs"] != {
            "N": 182, "L": 84, "K_inner": 2, "V_inner": 12, "P_inner": 0,
            "E_inner": 0, "K_outer_required": 5, "V_outer": 12, "S_outer": 12,
            "P_outer": 0, "E_outer": 0, "Q_holdout": 36,
        }
        or strategic["nominal_outer_folds_if_nested_inner_feasibility_is_ignored"] != 5
        or nested_strategic_fold_count(
            n_returns=182, lookback=84, inner_folds=2, inner_validation=12,
            outer_validation=12, outer_step=12, holdout=36,
        ) != strategic["jointly_feasible_complete_outer_folds"]
        or nested_strategic_minimum_n(
            lookback=84, inner_folds=2, inner_validation=12, outer_folds=5,
            outer_validation=12, outer_step=12, holdout=36,
        ) != strategic["minimum_N_at_zero_purge_and_embargo"]
        or strategic["shortfall_at_N_182"] != strategic["minimum_N_at_zero_purge_and_embargo"] - 182
        or strategic["required_five_outer_folds_feasible"] is not False
        or strategic["disposition"] != "infeasible_even_at_zero_purge_and_embargo"
        or pit["inputs"] != {
            "N": 182, "H": 12, "R_minimum_mature_training_labels": 120,
            "P": 0, "E": 0, "V": 12, "S": 12, "Q_holdout_origins": 24,
            "K_required": 3,
        }
        or pit["M_forward_label_origins"] != label_count(182, 12)
        or pit["naive_complete_outer_blocks_if_label_maturity_is_ignored"] != 2
        or pit["maturity_safe_first_test_origin"] != generic_first_test_origin(
            minimum_mature_labels=120, horizon=12
        )
        or generic_fold_count(
            n_returns=182, horizon=12, minimum_mature_labels=120,
            validation=12, step=12, holdout=24,
        ) != pit["maturity_safe_complete_outer_folds"]
        or generic_minimum_n(
            horizon=12, minimum_mature_labels=120, validation=12, step=12,
            holdout=24, folds=3,
        ) != pit["minimum_N_at_zero_purge_and_embargo"]
        or pit["shortfall_at_N_182"] != pit["minimum_N_at_zero_purge_and_embargo"] - 182
        or pit["required_three_outer_folds_feasible"] is not False
        or pit["disposition"]
        != (
            "infeasible_even_at_zero_purge_and_embargo_and_naive_origin_"
            "subtraction_overstates_feasibility"
        )
    ):
        raise ValueError("N=182 feasibility assessment differs")

    envelopes = payload["feasible_design_envelopes"]
    if (
        set(envelopes) != {
            "interpretation", "strategic_at_N_182_zero_gaps", "pit_at_N_182_zero_gaps",
            "prohibited_inference",
        }
        or envelopes["interpretation"]
        != "integer_parameter_regions_only_not_recommendations_and_not_selected_using_outcomes"
        or envelopes["prohibited_inference"]
        != (
            "the_contract_does_not_choose_among_envelopes_assert_statistical_"
            "power_or_authorize_shorter_training_holdout_or_horizon"
        )
    ):
        raise ValueError("feasible design envelope semantics differ")
    for envelope in envelopes["strategic_at_N_182_zero_gaps"]:
        count = nested_strategic_fold_count(
            n_returns=182, lookback=envelope["L_max"], inner_folds=envelope["K_inner"],
            inner_validation=envelope["V_inner"], outer_validation=envelope["V_outer"],
            outer_step=envelope["S_outer"], holdout=envelope["Q_holdout"],
        )
        if set(envelope) != {
            "L_max", "K_inner", "V_inner", "V_outer", "S_outer", "Q_holdout",
            "maximum_complete_outer_folds",
        } or count != envelope["maximum_complete_outer_folds"]:
            raise ValueError("strategic feasible design envelope differs")
    for envelope in envelopes["pit_at_N_182_zero_gaps"]:
        count = generic_fold_count(
            n_returns=182, horizon=envelope["H"], minimum_mature_labels=envelope["R"],
            validation=envelope["V"], step=envelope["S"], holdout=envelope["Q"],
        )
        expected_fields = {"H", "R", "V", "S", "Q", "maximum_complete_outer_folds"}
        if (
            set(envelope) != expected_fields
            or count != envelope["maximum_complete_outer_folds"]
        ):
            raise ValueError("PIT feasible design envelope differs")

    golden = payload["synthetic_golden_schedules"]
    generic_expected = generic_schedule(
        n_returns=20, horizon=3, minimum_mature_labels=4, purge=1, embargo=1,
        validation=2, step=2, holdout=3,
    )
    if not _strict_equal(
        {key: value for key, value in golden["generic_H3"].items() if key != "inputs"},
        generic_expected,
    ):
        raise ValueError("generic synthetic golden schedule differs")
    nested = golden["nested_strategic_H1"]
    nested_inputs = nested["inputs"]
    nested_expected = nested_strategic_schedule(
        n_returns=nested_inputs["N"], lookback=nested_inputs["L"],
        inner_folds=nested_inputs["K_inner"], inner_validation=nested_inputs["V_inner"],
        inner_purge=nested_inputs["P_inner"], inner_embargo=nested_inputs["E_inner"],
        outer_folds=nested_inputs["K_outer"], outer_validation=nested_inputs["V_outer"],
        outer_step=nested_inputs["S_outer"], outer_purge=nested_inputs["P_outer"],
        outer_embargo=nested_inputs["E_outer"], holdout=nested_inputs["Q_holdout"],
    )
    if not _strict_equal(
        {key: value for key, value in nested.items() if key != "inputs"}, nested_expected
    ):
        raise ValueError("nested synthetic golden schedule differs")

    completion = payload["completion_state"]
    if (
        set(completion) != {
            "calendar_index_semantics_frozen", "fold_arithmetic_frozen",
            "synthetic_schedule_tests_authorized", "date_only_series_level_eligibility_complete",
            "design_envelope_selected", "statistical_power_established",
            "tournament_preregistration_accepted", "PIT_preregistration_accepted", "winner_exists",
        }
        or any(completion[key] is not True for key in (
            "calendar_index_semantics_frozen", "fold_arithmetic_frozen",
            "synthetic_schedule_tests_authorized",
        ))
        or any(completion[key] is not False for key in set(completion) - {
            "calendar_index_semantics_frozen", "fold_arithmetic_frozen",
            "synthetic_schedule_tests_authorized",
        })
    ):
        raise ValueError("calendar fold completion state differs")
    if not _strict_equal(payload["authority"], EXPECTED_AUTHORITY):
        raise ValueError("calendar fold authority differs")
    return {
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


def load_and_validate_calendar_fold_contract(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_calendar_fold_contract(json.loads(path.read_text(encoding="utf-8")))
