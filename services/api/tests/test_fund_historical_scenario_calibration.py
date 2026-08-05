from __future__ import annotations

import copy

import pytest

from app.fund_policy.historical_scenario_calibration import (
    build_horizon_matched_joint_calibration,
)


def _series() -> dict:
    dates = [f"2025-{month:02d}-01" for month in range(1, 7)]
    return {
        "equity": {
            "series_kind": "return",
            "change_method": "compound_return",
            "unit": "decimal_return",
            "observations": [
                {"date": observed_at, "value": value}
                for observed_at, value in zip(dates, [0.99, 0.10, -0.05, 0.20, 0.00, -0.10])
            ],
            "lineage": {
                "source_id": "market_history",
                "source_content_hash": "a" * 64,
                "source_vintage": "2025-06-01",
                "semantic_measure": "total_return_pct",
                "point_in_time": True,
            },
        },
        "yield": {
            "series_kind": "level",
            "change_method": "difference",
            "unit": "basis_points",
            "observations": [
                {"date": observed_at, "value": value}
                for observed_at, value in zip(dates, [100, 110, 105, 130, 125, 120])
            ],
            "lineage": {
                "source_id": "macro_vintages",
                "source_content_hash": "b" * 64,
                "source_vintage": "2025-06-01",
                "semantic_measure": "change_bps",
                "point_in_time": True,
            },
        },
    }


def test_builds_horizon_matched_joint_rows_without_recombining_factors():
    result = build_horizon_matched_joint_calibration(
        _series(), horizon_periods=2, observation_frequency="monthly", minimum_windows=4
    )

    assert result["factor_order"] == ["equity", "yield"]
    assert result["horizon"]["window_count"] == 4
    first = result["joint_windows"][0]
    assert first["window_start"] == "2025-01-01"
    assert first["window_end"] == "2025-03-01"
    assert first["changes"]["equity"] == pytest.approx((1.10 * 0.95) - 1.0)
    assert first["changes"]["yield"] == 5.0
    assert all(list(row["changes"]) == ["equity", "yield"] for row in result["joint_windows"])


def test_relative_level_change_uses_the_same_shared_endpoints():
    series = _series()
    series["yield"]["change_method"] = "relative_change"
    result = build_horizon_matched_joint_calibration(
        series, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
    )
    assert result["joint_windows"][0]["changes"]["yield"] == pytest.approx(0.05)


def test_hash_and_provenance_are_deterministic_across_mapping_order():
    first = build_horizon_matched_joint_calibration(
        _series(), horizon_periods=2, observation_frequency="monthly", minimum_windows=4
    )
    reversed_series = dict(reversed(list(_series().items())))
    second = build_horizon_matched_joint_calibration(
        reversed_series, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
    )

    assert first == second
    assert len(first["content_hash"]) == 64
    assert len(first["provenance"]["normalized_input_content_hash"]) == 64
    assert first["provenance"]["source_lineage"]["equity"]["source_content_hash"] == "a" * 64


def test_candidate_never_claims_acceptance_or_account_execution():
    result = build_horizon_matched_joint_calibration(
        _series(), horizon_periods=2, observation_frequency="monthly", minimum_windows=4
    )
    assert result["calibration_accepted"] is False
    assert result["acceptance_status"].startswith("pending")
    assert result["controls"] == {
        "database_write_performed": False,
        "account_results_generated": False,
        "scenario_selection_performed": False,
        "capital_deployment_authorized": False,
    }


def test_fails_closed_when_factor_dates_are_misaligned():
    series = _series()
    series["yield"]["observations"][2]["date"] = "2025-03-02"
    with pytest.raises(ValueError, match="misaligned"):
        build_horizon_matched_joint_calibration(
            series, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
        )


def test_fails_closed_when_a_shared_month_is_missing():
    series = _series()
    for spec in series.values():
        spec["observations"].pop(2)
    with pytest.raises(ValueError, match="consecutive calendar months"):
        build_horizon_matched_joint_calibration(
            series, horizon_periods=1, observation_frequency="monthly", minimum_windows=4
        )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_fails_closed_on_non_finite_observations(value):
    series = _series()
    series["equity"]["observations"][2]["value"] = value
    with pytest.raises(ValueError, match="finite"):
        build_horizon_matched_joint_calibration(
            series, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
        )


def test_fails_closed_on_insufficient_shared_windows():
    with pytest.raises(ValueError, match="insufficient shared history"):
        build_horizon_matched_joint_calibration(
            _series(), horizon_periods=3, observation_frequency="monthly", minimum_windows=4
        )


def test_fails_closed_on_invalid_lineage_and_loss_beyond_total_return():
    missing_lineage = _series()
    missing_lineage["equity"]["lineage"].pop("source_content_hash")
    with pytest.raises(ValueError, match="complete source lineage"):
        build_horizon_matched_joint_calibration(
            missing_lineage, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
        )

    invalid_return = _series()
    invalid_return["equity"]["observations"][1]["value"] = -1.0
    with pytest.raises(ValueError, match="greater than -1"):
        build_horizon_matched_joint_calibration(
            invalid_return, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
        )


def test_fails_closed_on_unsorted_or_duplicate_dates_and_zero_relative_base():
    unsorted = _series()
    unsorted["equity"]["observations"][1:3] = reversed(
        unsorted["equity"]["observations"][1:3]
    )
    with pytest.raises(ValueError, match="unique and increasing"):
        build_horizon_matched_joint_calibration(
            unsorted, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
        )

    zero_base = copy.deepcopy(_series())
    zero_base["yield"]["change_method"] = "relative_change"
    zero_base["yield"]["observations"][0]["value"] = 0.0
    with pytest.raises(ValueError, match="non-zero window start"):
        build_horizon_matched_joint_calibration(
            zero_base, horizon_periods=2, observation_frequency="monthly", minimum_windows=4
        )
