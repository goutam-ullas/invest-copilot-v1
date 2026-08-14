"""Adversarial no-results tests for Stage 3 PIT methodology v2."""

from __future__ import annotations

import copy
import hashlib
import json
import math
from datetime import date
from pathlib import Path

import pytest

from app.fund_policy.pit_calibration_methodology import (
    EXPECTED_PREREGISTRATION,
    REPOSITORY_BINDINGS,
    TECHNOLOGY_RELATIVE_AGGREGATION_METHOD,
    V1_AUDIT_SHA256,
    build_sensitivity_plan,
    expanding_window_thresholds,
    select_non_overlapping_episodes,
    technology_relative_two_leg_horizon_return,
    validate_preregistration,
    validate_repository_bindings,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
V1_PATH = REPO_ROOT / "docs/fund/stage3-pit-calibration-methodology-prereg-2026-08-06.json"
V2_PATH = REPO_ROOT / "docs/fund/stage3-pit-calibration-methodology-prereg-v2-2026-08-06.json"


def _month(year: int, month: int) -> str:
    return date(year + (month - 1) // 12, (month - 1) % 12 + 1, 1).isoformat()


def _episodes(counts=(3, 3, 3, 3)):
    cells = EXPECTED_PREREGISTRATION["phase_sensitivity"]["joint_phase_cells"]
    ordered_cells = [cell for cell, count in zip(cells, counts) for _ in range(count)]
    return [
        {"episode_number": number, "joint_phase_cell": cell}
        for number, cell in enumerate(ordered_cells, start=1)
    ]


def _return_leg(values, *, start_month=2):
    return [
        {"period": _month(2025, start_month + index), "monthly_return": value}
        for index, value in enumerate(values)
    ]


def test_v1_audit_artifact_is_preserved_byte_for_byte():
    assert hashlib.sha256(V1_PATH.read_bytes()).hexdigest() == V1_AUDIT_SHA256


def test_repository_v2_matches_pending_immutable_contract():
    artifact = json.loads(V2_PATH.read_text(encoding="utf-8"))
    result = validate_preregistration(artifact)

    assert artifact == EXPECTED_PREREGISTRATION
    assert result["valid"] is True
    assert result["status"] == "preregistration_pending_exact_vintage_manifest_binding"
    assert result["final_freeze_permitted"] is False
    assert result["empirical_results_present"] is False
    assert all(value is False for value in artifact["authority"].values())


def test_exact_repository_bindings_match_without_reading_outcomes():
    validate_repository_bindings()
    for name in (
        "scenario_config",
        "named_scenario_mapping_code",
        "joint_calibration_code",
        "scenario_registry_code",
    ):
        binding = REPOSITORY_BINDINGS[name]
        assert hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding[
            "file_sha256"
        ]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value.update(owner_profile_id="another_owner"),
        lambda value: value["scope"].update(horizons_months=[3.0, 6, 12]),
        lambda value: value["minimum_evidence"].update(phase_conditioned_total=8.0),
        lambda value: value["minimum_evidence"].update(per_joint_phase_cell=True),
        lambda value: value["factor_methodology"].update(marginal_recombination_permitted=True),
        lambda value: value["repository_bindings"].update(named_scenario_contract_sha256="0" * 64),
        lambda value: value["authority"].update(scenario_outcomes_authorized=True),
    ],
)
def test_contract_mutation_and_bool_int_bypasses_fail_closed(mutation):
    artifact = copy.deepcopy(EXPECTED_PREREGISTRATION)
    mutation(artifact)
    with pytest.raises(ValueError):
        validate_preregistration(artifact)


def test_vintage_hashes_cannot_be_added_to_v2_or_used_to_claim_final_freeze():
    artifact = copy.deepcopy(EXPECTED_PREREGISTRATION)
    artifact["vintage_manifest_binding"]["exact_manifest_hashes"] = ["0" * 64]
    artifact["vintage_manifest_binding"]["status"] = "bound"
    artifact["vintage_manifest_binding"]["final_freeze_permitted"] = True
    with pytest.raises(ValueError):
        validate_preregistration(artifact)


@pytest.mark.parametrize(
    "field",
    ["scenario_outcomes", "empirical_outcomes", "calibration_estimates", "factor_outcomes"],
)
def test_result_field_smuggling_fails_closed(field):
    artifact = copy.deepcopy(EXPECTED_PREREGISTRATION)
    artifact[field] = []
    with pytest.raises(ValueError, match="empirical result field"):
        validate_preregistration(artifact)


def test_expanding_thresholds_exclude_current_and_future_values():
    thresholds = expanding_window_thresholds(list(range(1, 121)) + [10_000])
    assert thresholds == [
        {
            "observation_index": 120,
            "prior_observations": 120,
            "lower_threshold": 24.0,
            "upper_threshold": 96.0,
        }
    ]


@pytest.mark.parametrize(
    ("values", "minimum"),
    [([1.0] * 121, True), ([1.0] * 120 + [True], 120), ([1.0] * 120 + [float("nan")], 120)],
)
def test_threshold_type_bypasses_fail_closed(values, minimum):
    with pytest.raises(ValueError):
        expanding_window_thresholds(values, minimum_prior_months=minimum)


def test_one_date_convention_and_integer_horizons_are_enforced():
    first_day = {
        "period": "2025-01-01",
        "triggered": True,
        "growth_phase": "rising",
        "inflation_phase": "falling",
    }
    month_end = {**first_day, "period": "2025-01-31"}
    assert select_non_overlapping_episodes([first_day], horizon_months=3)
    with pytest.raises(ValueError, match="first calendar day"):
        select_non_overlapping_episodes([month_end], horizon_months=3)
    for invalid_horizon in (True, 3.0, 9):
        with pytest.raises(ValueError):
            select_non_overlapping_episodes([first_day], horizon_months=invalid_horizon)


def test_contiguous_triggers_count_once_and_windows_do_not_overlap():
    triggers = {1, 2, 4, 6, 8}
    rows = [
        {
            "period": _month(2025, number),
            "triggered": number in triggers,
            "growth_phase": "rising" if number in {1, 6} else "falling",
            "inflation_phase": "falling" if number in {1, 8} else "rising",
        }
        for number in range(1, 11)
    ]
    episodes = select_non_overlapping_episodes(rows, horizon_months=3)
    assert [episode["start_period"] for episode in episodes] == [
        "2025-01-01",
        "2025-04-01",
        "2025-08-01",
    ]
    assert episodes[0]["end_period"] == "2025-02-01"
    assert all("outcome" not in key for episode in episodes for key in episode)


def test_technology_relative_compounds_each_synthetic_leg_then_subtracts():
    technology_returns = [0.10, -0.05, 0.02]
    global_returns = [0.03, 0.01, -0.02]
    result = technology_relative_two_leg_horizon_return(
        _return_leg(technology_returns),
        _return_leg(global_returns),
        episode_start_period="2025-01-01",
        horizon_months=3,
    )

    expected_technology = math.prod(1.0 + value for value in technology_returns) - 1.0
    expected_global = math.prod(1.0 + value for value in global_returns) - 1.0
    naive_active_compound = math.prod(
        1.0 + technology_return - global_return
        for technology_return, global_return in zip(technology_returns, global_returns)
    ) - 1.0
    assert {
        key: result[key]
        for key in (
            "episode_start_period",
            "window_start_period",
            "window_end_period",
            "horizon_months",
            "aggregation_method",
        )
    } == {
        "episode_start_period": "2025-01-01",
        "window_start_period": "2025-02-01",
        "window_end_period": "2025-04-01",
        "horizon_months": 3,
        "aggregation_method": TECHNOLOGY_RELATIVE_AGGREGATION_METHOD,
    }
    assert result["technology_compounded_return"] == pytest.approx(expected_technology)
    assert result["global_compounded_return"] == pytest.approx(expected_global)
    assert result["technology_relative_return"] == pytest.approx(
        expected_technology - expected_global
    )
    assert result["technology_relative_return"] != pytest.approx(naive_active_compound)


def test_technology_relative_rejects_naive_active_return_compounding():
    with pytest.raises(ValueError, match="active returns must not be compounded"):
        technology_relative_two_leg_horizon_return(
            _return_leg([0.10, -0.05, 0.02]),
            _return_leg([0.03, 0.01, -0.02]),
            episode_start_period="2025-01-01",
            horizon_months=3,
            aggregation_method="compound_monthly_active_returns",
        )


def test_technology_relative_requires_both_complete_aligned_legs():
    complete = _return_leg([0.01, 0.02, 0.03])
    with pytest.raises(ValueError, match="exactly horizon_months rows"):
        technology_relative_two_leg_horizon_return(
            complete,
            complete[:2],
            episode_start_period="2025-01-01",
            horizon_months=3,
        )
    with pytest.raises(ValueError, match="sequence of monthly return rows"):
        technology_relative_two_leg_horizon_return(
            complete,
            None,
            episode_start_period="2025-01-01",
            horizon_months=3,
        )

    shifted = _return_leg([0.01, 0.02, 0.03], start_month=3)
    with pytest.raises(ValueError, match="dates must align exactly"):
        technology_relative_two_leg_horizon_return(
            complete,
            shifted,
            episode_start_period="2025-01-01",
            horizon_months=3,
        )


def test_technology_relative_enforces_exact_horizon_dates_and_valid_returns():
    complete = _return_leg([0.01, 0.02, 0.03])
    for invalid_horizon in (True, 3.0, 9):
        with pytest.raises(ValueError):
            technology_relative_two_leg_horizon_return(
                complete,
                complete,
                episode_start_period="2025-01-01",
                horizon_months=invalid_horizon,
            )

    wrong_window = _return_leg([0.01, 0.02, 0.03], start_month=3)
    with pytest.raises(ValueError, match=r"exactly t\+1 through t\+h"):
        technology_relative_two_leg_horizon_return(
            wrong_window,
            wrong_window,
            episode_start_period="2025-01-01",
            horizon_months=3,
        )

    gap = [complete[0], complete[2], {"period": "2025-05-01", "monthly_return": 0.04}]
    with pytest.raises(ValueError, match="unique consecutive months"):
        technology_relative_two_leg_horizon_return(
            gap,
            gap,
            episode_start_period="2025-01-01",
            horizon_months=3,
        )

    for invalid_return in (True, float("nan"), -1.01):
        invalid = _return_leg([0.01, invalid_return, 0.03])
        with pytest.raises(ValueError):
            technology_relative_two_leg_horizon_return(
                invalid,
                complete,
                episode_start_period="2025-01-01",
                horizon_months=3,
            )

    overflowing = _return_leg([1e308, 1e308, 1e308])
    with pytest.raises(ValueError, match="compounded leg returns must be finite"):
        technology_relative_two_leg_horizon_return(
            overflowing,
            complete,
            episode_start_period="2025-01-01",
            horizon_months=3,
        )

    total_loss = _return_leg([0.01, -1.0, 0.0])
    result = technology_relative_two_leg_horizon_return(
        total_loss,
        complete,
        episode_start_period="2025-01-01",
        horizon_months=3,
    )
    assert result["technology_compounded_return"] == -1.0

    impossible_recovery = _return_leg([0.01, -1.0, 0.01])
    with pytest.raises(ValueError, match="after a total loss must be zero"):
        technology_relative_two_leg_horizon_return(
            impossible_recovery,
            complete,
            episode_start_period="2025-01-01",
            horizon_months=3,
        )


def test_sensitivity_floors_are_all_enforced():
    with pytest.raises(ValueError, match="eight episodes"):
        build_sensitivity_plan(_episodes((2, 2, 2, 1)))
    with pytest.raises(ValueError, match="every joint phase cell"):
        build_sensitivity_plan(_episodes((4, 3, 3, 2)))
    bad_number = _episodes()
    bad_number[0]["episode_number"] = True
    with pytest.raises(ValueError, match="positive integer"):
        build_sensitivity_plan(bad_number)


def test_valid_sensitivity_plan_has_phase_early_late_and_whole_episode_loo():
    plan = build_sensitivity_plan(_episodes())
    assert plan["episode_count"] == 12
    assert len(plan["early_episode_numbers"]) == 6
    assert len(plan["late_episode_numbers"]) == 6
    assert set(plan["phase_cell_counts"].values()) == {3}
    assert len(plan["leave_one_episode_out"]) == 12
    assert {item["remaining_episode_count"] for item in plan["leave_one_episode_out"]} == {11}
    assert plan["all_evidence_floors_met"] is True
    assert plan["outcomes_calculated"] is False
