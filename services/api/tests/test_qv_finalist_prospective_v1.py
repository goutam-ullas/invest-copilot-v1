import pytest

from app.fund_policy.qv_finalist_prospective_v1 import (
    build_paper_rows,
    finalist_matrix,
    initial_entry_cost_plan,
    paper_configuration_return,
)


def test_finalist_matrix_is_frozen_fifteen_cells() -> None:
    rows = finalist_matrix()
    assert len(rows) == 15
    assert len({row["configuration_id"] for row in rows}) == 15
    assert sum(bool(row["qv_boundary_only"]) for row in rows) == 3
    assert sum(bool(row["qv_comparator"]) for row in rows) == 3


def test_initial_entry_cost_plan_scales_commission_and_spread() -> None:
    result = initial_entry_cost_plan(
        portfolio_nav_eur=307_000,
        qv_weight_of_nav=0.135,
        maximum_qv_name_weight=0.13220929917434687,
    )
    assert result["qv_notional_eur"] == pytest.approx(41_445)
    assert result["minimum_commission_eur"] == pytest.approx(70 / 1.17)
    assert result["total_planning_cost_bps_of_qv"] == pytest.approx(19.44, abs=0.02)


def test_zero_dose_has_no_qv_cost() -> None:
    result = initial_entry_cost_plan(portfolio_nav_eur=307_000, qv_weight_of_nav=0, maximum_qv_name_weight=0.13)
    assert result["total_planning_cost_eur"] == 0
    assert result["order_count_assumption"] == 0


def test_paper_return_uses_active_overlay() -> None:
    result = paper_configuration_return(base_point_return=0.02, qv_return=0.03, broad_us_return=0.01, point="R12", dose=0.20)
    assert result == pytest.approx(0.0227)
    with pytest.raises(ValueError):
        paper_configuration_return(base_point_return=0.02, qv_return=0.03, broad_us_return=0.01, point="R12", dose=0.15)


def test_build_paper_rows_emits_all_cells() -> None:
    observations = [{
        "session": "2026-08-24",
        "base_R10_return": 0.01,
        "base_R12_return": 0.012,
        "base_R14_return": 0.014,
        "qv_return": 0.02,
        "broad_us_return": 0.015,
    }]
    rows = build_paper_rows(observations)
    assert len(rows) == 15
    assert next(row for row in rows if row["configuration_id"] == "R10_Q00")["paper_return"] == pytest.approx(0.01)
