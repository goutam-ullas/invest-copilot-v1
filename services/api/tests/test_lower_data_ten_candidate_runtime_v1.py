from __future__ import annotations

from datetime import date
from decimal import Decimal

import numpy as np
import pytest

from app.fund_policy import lower_data_ten_candidate_runtime_v1 as runtime


def _months() -> list[str]:
    values = []
    year, month = 2011, 5
    for _ in range(182):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        last = date.fromordinal(date(next_year, next_month, 1).toordinal() - 1)
        values.append(last.isoformat())
        year, month = next_year, next_month
    return values


def _fixture(returns: np.ndarray | None = None):
    matrix = np.zeros((182, 6), dtype=np.float64) if returns is None else returns
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v1_golden_zero",
        "month_ends": _months(),
        "sleeves": list(runtime.SLEEVES),
        "synthetic_returns": matrix.tolist(),
    }


def _prior(diagonal: str = "0.000100000000") -> runtime.PriorEstimate:
    covariance = tuple(
        tuple(Decimal(diagonal) if i == j else Decimal("0") for j in range(6))
        for i in range(6)
    )
    return runtime.PriorEstimate(
        mean_mid=tuple(Decimal("0.030000000000") for _ in range(6)),
        mean_half_width=tuple(Decimal("0.005000000000") for _ in range(6)),
        covariance=covariance,
    )


def test_contract_and_exact_candidate_grid_are_bound():
    result = runtime.validate_contract()
    assert result["valid"] is True
    assert result["candidate_count"] == 10
    assert result["private_evidence_consumption_authorized"] is False
    assert result["trades_authorized"] is False
    assert len(runtime.GRID_UNITS) == 3370
    assert len(set(runtime.GRID_UNITS)) == 3370


def test_compiler_accepts_only_exact_in_memory_synthetic_fixture():
    compiled = runtime.compile_synthetic_fixture(_fixture())
    assert compiled["returns"].shape == (182, 6)

    real = _fixture()
    real["dataset_kind"] = "real_evidence"
    with pytest.raises(runtime.SyntheticOnlyError):
        runtime.compile_synthetic_fixture(real)
    with pytest.raises(runtime.SyntheticOnlyError):
        runtime.compile_synthetic_fixture({"path": "/private/evidence.csv"})


def test_prior_estimator_closes_degenerate_oas_and_is_positive_definite():
    estimate = runtime.estimate_prior(np.zeros((60, 6), dtype=np.float64))
    assert estimate.mean_mid == (Decimal("0E-12"),) * 6
    assert estimate.mean_half_width == (Decimal("0.005000000000"),) * 6
    matrix = np.asarray([[float(value) for value in row] for row in estimate.covariance])
    assert np.linalg.eigvalsh(matrix).min() > 0


def test_risk_band_boundaries_are_exact_and_lower_bounds_are_strict_after_f1():
    assert runtime._in_risk_band(Decimal("0.075") ** 2, runtime.TIERS["F1_defensive_25_equity"])
    assert not runtime._in_risk_band(Decimal("0.075") ** 2, runtime.TIERS["F2_balanced_45_equity"])
    assert runtime._in_risk_band(Decimal("0.10") ** 2, runtime.TIERS["F2_balanced_45_equity"])


def test_optimizer_uses_actual_continuous_holdings_and_complete_enumeration():
    holdings = (0.253, 0.297, 0.151, 0.099, 0.051, 0.149)
    decision = runtime.select_optimizer_target(_prior(), holdings, "F1_defensive_25_equity")
    assert decision["status"] == "synthetic_target_only"
    assert decision["candidates_generated"] == 3370
    expected = runtime._actual_turnover(
        tuple(Decimal(unit) * runtime.GRID_STEP for unit in decision["units"]),
        tuple(runtime._decimal_from_float(value) for value in holdings),
    )
    assert Decimal(decision["actual_one_way_turnover"]) == expected
    assert Decimal(decision["actual_one_way_turnover"]) <= Decimal("0.25")


def test_optimizer_records_origin_infeasible_without_relaxing_risk_band():
    decision = runtime.select_optimizer_target(_prior("0.000000000001"), runtime.ANCHORS["F5_maximum_liquid_growth_100_equity"], "F5_maximum_liquid_growth_100_equity")
    assert decision == {
        "status": "origin_infeasible",
        "candidates_generated": 3370,
        "feasible_candidates": 0,
    }


def test_static_canonical_ledger_stops_at_first_turnover_breach():
    returns = np.zeros((182, 6), dtype=np.float64)
    returns[60:67, 0] = 10.0
    compiled = runtime.compile_synthetic_fixture(_fixture(returns))
    result = runtime.execute_static_synthetic(compiled, "F1_defensive_25_equity")
    assert result["eligible"] is False
    assert result["failure_reason"] == "static_per_rebalance_turnover_breach"
    assert len(result["canonical_ledger"]) == 1
    assert result["nominal_diagnostics"] is None


def test_nominal_metrics_preserve_unavailable_real_failure_probability():
    ledger = [
        {"net_return": 0.01, "turnover": 0.02, "trade_cost": 0.0001, "cash_weight": 0.1},
        {"net_return": -0.02, "turnover": 0.00, "trade_cost": 0.0, "cash_weight": 0.1},
        {"net_return": 0.03, "turnover": 0.01, "trade_cost": 0.00005, "cash_weight": 0.1},
    ]
    metrics = runtime.nominal_metrics(ledger)
    assert metrics["failure_probability"] is None
    assert metrics["maximum_drawdown"] < 0
    assert metrics["expected_shortfall_5pct"] == pytest.approx(0.02)
    assert metrics["annualized_turnover"] == pytest.approx(0.12)


def test_stationary_bootstrap_rng_consumption_is_frozen():
    indices = runtime.stationary_bootstrap_indices(5, 6, 2, 123)
    assert indices.tolist() == [[2, 3, 4, 0, 1], [0, 1, 2, 3, 4]]
    assert np.array_equal(indices, runtime.stationary_bootstrap_indices(5, 6, 2, 123))


def test_zero_return_static_path_has_122_origins_and_no_selection_output():
    compiled = runtime.compile_synthetic_fixture(_fixture())
    result = runtime.execute_static_synthetic(compiled, "F2_balanced_45_equity")
    assert result["eligible"] is True
    assert len(result["canonical_ledger"]) == 122
    assert result["nominal_diagnostics"]["nominal_geometric_return"] < 0
    assert result["nominal_diagnostics"]["failure_probability"] is None
