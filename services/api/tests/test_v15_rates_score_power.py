from __future__ import annotations

import pytest

from app.fund_policy.v15_rates_score_power import (
    block_count_power_grid,
    estimate_power_curve,
    evaluation_origins,
    power_disposition,
)


def test_evaluation_origins_reserve_resolved_labels_and_freeze_phase():
    assert evaluation_origins(
        first_feature_origin="2011-02", last_outcome_month="2026-07"
    ) == [f"{year}-02" for year in range(2017, 2026)]


def test_power_curve_is_monotone_and_results_blind():
    curve = estimate_power_curve(
        blocks=10,
        standardized_effects=(0.0, 0.5, 1.0),
        trials=10_000,
        seed=7,
    )
    values = list(curve.power_by_standardized_effect.values())
    assert values[0] == pytest.approx(0.10, abs=0.02)
    assert values == sorted(values)
    assert 0.5 < curve.mde_80 < 1.5


def test_heavy_tail_and_dependence_sensitivities_are_supported():
    heavy = estimate_power_curve(
        blocks=10,
        standardized_effects=(0.5,),
        trials=10_000,
        seed=9,
        distribution="student_t3",
    )
    assert 0.0 < heavy.power_by_standardized_effect["0.50"] < 1.0
    dependent = estimate_power_curve(
        blocks=10,
        standardized_effects=(0.5,),
        trials=5_000,
        seed=11,
        distribution="ar1_rho_0_5",
    )
    assert 0.0 < dependent.power_by_standardized_effect["0.50"] < 1.0
    highly_dependent = estimate_power_curve(
        blocks=10,
        standardized_effects=(0.5,),
        trials=5_000,
        seed=11,
        distribution="ar1_rho_0_75",
    )
    assert 0.0 < highly_dependent.power_by_standardized_effect["0.50"] < 1.0
    assert (
        highly_dependent.power_by_standardized_effect["0.50"]
        < dependent.power_by_standardized_effect["0.50"]
    )


def test_block_grid_reports_declared_seeds_and_uncertainty():
    grid = block_count_power_grid(
        block_counts=(9, 12),
        standardized_effects=(0.5,),
        trials=5_000,
        seed=100,
    )
    assert grid["9"]["seed"] == 109
    assert grid["12"]["monte_carlo_standard_error_max"] > 0


@pytest.mark.parametrize(
    "moderate,large,expected",
    [
        (0.81, 0.95, "MODERATE_EDGE_TEST_FEASIBLE_ONLY_UNDER_FROZEN_SENSITIVITIES"),
        (0.60, 0.90, "MODERATE_EDGE_UNDERPOWERED_LARGE_EDGE_FEASIBLE_ONLY_UNDER_FROZEN_SENSITIVITIES"),
        (0.40, 0.70, "HISTORICAL_V3_1_UNDERPOWERED_PROSPECTIVE_ONLY"),
    ],
)
def test_power_disposition_covers_every_gate(moderate, large, expected):
    assert power_disposition(
        moderate_power=moderate, large_edge_power=large
    ) == expected


@pytest.mark.parametrize("blocks,trials", [(2, 10_000), (10, 999)])
def test_undersized_simulation_rejected(blocks, trials):
    with pytest.raises(ValueError, match="undersized"):
        estimate_power_curve(
            blocks=blocks,
            standardized_effects=(0.5,),
            trials=trials,
        )
