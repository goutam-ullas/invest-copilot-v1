from __future__ import annotations

from datetime import date
from decimal import Decimal

import numpy as np
import pytest

from app.fund_policy import lower_data_ten_candidate_runtime_v3 as runtime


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
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_golden_zero",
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
    assert runtime.__all__ == ["execute_synthetic_fixture", "validate_contract"]


def test_compiler_accepts_only_exact_in_memory_synthetic_fixture():
    compiled = runtime._compile_synthetic_fixture(_fixture())
    assert compiled["returns"].shape == (182, 6)

    real = _fixture()
    real["dataset_kind"] = "real_evidence"
    with pytest.raises(runtime.SyntheticOnlyError):
        runtime._compile_synthetic_fixture(real)
    with pytest.raises(runtime.SyntheticOnlyError):
        runtime._compile_synthetic_fixture({"path": "/private/evidence.csv"})


def test_compilation_automatically_enforces_contract_binding(monkeypatch):
    monkeypatch.setattr(runtime, "CONTRACT_SHA256", "0" * 64)
    with pytest.raises(runtime.TenCandidateRuntimeError, match="contract bytes differ"):
        runtime._compile_synthetic_fixture(_fixture())


def test_compiler_rejects_non_month_end_dates():
    fixture = _fixture()
    fixture["month_ends"][0] = "2011-05-30"
    with pytest.raises(runtime.TenCandidateRuntimeError, match="calendar month end"):
        runtime._compile_synthetic_fixture(fixture)


def test_prior_estimator_closes_degenerate_oas_and_is_positive_definite():
    estimate = runtime._estimate_prior(np.zeros((60, 6), dtype=np.float64))
    assert estimate.mean_mid == (Decimal("0E-12"),) * 6
    assert estimate.mean_half_width == (Decimal("0.005000000000"),) * 6
    matrix = np.asarray([[float(value) for value in row] for row in estimate.covariance])
    assert np.linalg.eigvalsh(matrix).min() > 0


def test_risk_band_boundaries_are_exact_and_lower_bounds_are_strict_after_f1():
    assert runtime._in_risk_band(Decimal("0.075") ** 2, runtime.TIERS["F1_defensive_25_equity"])
    assert not runtime._in_risk_band(Decimal("0.075") ** 2, runtime.TIERS["F2_balanced_45_equity"])
    assert runtime._in_risk_band(Decimal("0.10") ** 2, runtime.TIERS["F2_balanced_45_equity"])


def test_exact_turnover_ceiling_is_admitted_and_epsilon_above_is_rejected():
    assert runtime._turnover_is_feasible(Decimal("0.250000000000")) is True
    assert runtime._turnover_is_feasible(Decimal("0.250000000001")) is False
    assert runtime._static_turnover_is_feasible(0.25) is True
    assert runtime._static_turnover_is_feasible(float(np.nextafter(0.25, 1.0))) is False


def test_optimizer_uses_actual_continuous_holdings_and_complete_enumeration():
    holdings = (0.253, 0.297, 0.151, 0.099, 0.051, 0.149)
    decision = runtime._select_optimizer_target(_prior(), holdings, "F1_defensive_25_equity")
    assert decision["status"] == "synthetic_target_only"
    assert decision["candidates_generated"] == 3370
    expected = runtime._actual_turnover(
        tuple(Decimal(unit) * runtime.GRID_STEP for unit in decision["units"]),
        tuple(runtime._decimal_from_float(value) for value in holdings),
    )
    assert Decimal(decision["actual_one_way_turnover"]) == expected
    assert Decimal(decision["actual_one_way_turnover"]) <= Decimal("0.25")

    with pytest.raises(runtime.TenCandidateRuntimeError, match="exactly six"):
        runtime._select_optimizer_target(_prior(), holdings[:5], "F1_defensive_25_equity")


def test_direct_twelve_place_conversion_and_exact_tie_break_are_frozen():
    assert runtime._decimal_from_float(0.2317646500235) == Decimal("0.231764650023")
    common = (Decimal("1"), Decimal("0.1"), (5, 6, 3, 2, 1, 3), Decimal("0.01"), Decimal("0.001"))
    assert runtime._candidate_is_better(common, None)
    assert runtime._candidate_is_better((common[0], Decimal("0.09"), common[2], common[3], common[4]), common)
    assert runtime._candidate_is_better((common[0], common[1], (4, 7, 3, 2, 1, 3), common[3], common[4]), common)


def test_optimizer_records_origin_infeasible_without_relaxing_risk_band():
    decision = runtime._select_optimizer_target(_prior("0.000000000001"), runtime.ANCHORS["F5_maximum_liquid_growth_100_equity"], "F5_maximum_liquid_growth_100_equity")
    assert decision == {
        "status": "origin_infeasible",
        "candidates_generated": 3370,
        "feasible_candidates": 0,
    }


def test_static_canonical_ledger_stops_at_first_turnover_breach():
    returns = np.zeros((182, 6), dtype=np.float64)
    returns[60:67, 0] = 10.0
    compiled = runtime._compile_synthetic_fixture(_fixture(returns))
    result = runtime._execute_static_synthetic(compiled, "F1_defensive_25_equity")
    assert result["eligible"] is False
    assert result["failure_reason"] == "static_per_rebalance_turnover_breach"
    assert len(result["canonical_ledger"]) == 1
    assert result["nominal_diagnostics"] is None
    assert result["failure_event"]["origin"] == "2016-06-30"
    assert result["failure_event"]["measured_one_way_turnover"] > 0.25
    assert result["failure_event"]["trade_executed"] is False


def test_nonpositive_net_factor_fails_closed():
    with pytest.raises(runtime.TenCandidateRuntimeError, match="nonpositive net factor"):
        runtime._apply_origin(np.asarray(runtime.ANCHORS["F5_maximum_liquid_growth_100_equity"]), np.full(6, -0.999999), 0.001)


def test_nonfinite_cumulative_diagnostic_marks_completed_static_path_ineligible():
    returns = np.zeros((182, 6), dtype=np.float64)
    returns[60:] = 1e300
    compiled = runtime._compile_synthetic_fixture(_fixture(returns))
    result = runtime._execute_static_synthetic(compiled, "F2_balanced_45_equity")
    assert result["eligible"] is False
    assert result["failure_reason"] == "nonfinite_nominal_diagnostic"
    assert result["failure_event"]["path_complete"] is True
    assert result["nominal_diagnostics"] is None


def test_nominal_metrics_preserve_unavailable_real_failure_probability():
    ledger = [
        {"net_return": 0.01, "turnover": 0.02, "trade_cost": 0.0001, "cash_weight": 0.1},
        {"net_return": -0.02, "turnover": 0.00, "trade_cost": 0.0, "cash_weight": 0.1},
        {"net_return": 0.03, "turnover": 0.01, "trade_cost": 0.00005, "cash_weight": 0.1},
    ]
    metrics = runtime._nominal_metrics(ledger)
    assert metrics["failure_probability"] is None
    assert metrics["maximum_drawdown"] < 0
    assert metrics["expected_shortfall_5pct"] == pytest.approx(0.02)
    assert metrics["annualized_turnover"] == pytest.approx(0.12)


def test_stationary_bootstrap_rng_consumption_is_frozen():
    indices = runtime._stationary_bootstrap_indices(5, 6, 2, 123)
    assert indices.tolist() == [[2, 3, 4, 0, 1], [0, 1, 2, 3, 4]]
    assert np.array_equal(indices, runtime._stationary_bootstrap_indices(5, 6, 2, 123))


def test_zero_return_static_path_has_122_origins_and_no_selection_output():
    compiled = runtime._compile_synthetic_fixture(_fixture())
    result = runtime._execute_static_synthetic(compiled, "F2_balanced_45_equity")
    assert result["eligible"] is True
    assert len(result["canonical_ledger"]) == 122
    assert result["nominal_diagnostics"]["nominal_geometric_return"] < 0
    assert result["nominal_diagnostics"]["failure_probability"] is None


def test_full_ten_path_orchestration_has_no_partial_uncertainty_or_selection():
    result = runtime.execute_synthetic_fixture(_fixture())
    assert len(result["candidates"]) == 10
    assert result["winner"] is None and result["ranking"] is None
    assert result["Pareto_owner_options"] is None
    assert result["nominal_uncertainty"]["status"] == "unavailable_incomplete_candidate_set"
    assert result["nominal_uncertainty"]["partial_intervals_returned"] is False
    assert any(candidate["failure_event"] for candidate in result["candidates"] if not candidate["eligible"])


def test_eligible_ten_path_orchestration_automatically_invokes_uncertainty(monkeypatch):
    calls = {"static": 0, "optimizer": 0, "uncertainty": 0}

    def eligible_candidate(_compiled, name, family):
        calls[family] += 1
        ledger = [{"net_return": 0.001, "turnover": 0.0, "trade_cost": 0.0, "cash_weight": 0.1} for _ in range(122)]
        return {"candidate": f"{family}_{name}", "eligible": True, "failure_reason": None, "failure_event": None, "canonical_ledger": ledger, "nominal_diagnostics": {}}

    monkeypatch.setattr(runtime, "_execute_static_synthetic", lambda compiled, name: eligible_candidate(compiled, name, "static"))
    monkeypatch.setattr(runtime, "_execute_optimizer_synthetic", lambda compiled, name: eligible_candidate(compiled, name, "optimizer"))

    def uncertainty(candidates, *, dataset_id):
        calls["uncertainty"] += 1
        assert len(candidates) == 10
        assert dataset_id.startswith("synthetic_lower_data_ten_candidate_v3_")
        return {"status": "synthetic_fixed_path_uncertainty_only"}

    monkeypatch.setattr(runtime, "_bootstrap_uncertainty", uncertainty)
    result = runtime.execute_synthetic_fixture(_fixture())
    assert calls == {"static": 5, "optimizer": 5, "uncertainty": 1}
    assert result["nominal_uncertainty"]["status"] == "synthetic_fixed_path_uncertainty_only"


def test_complete_uncertainty_engine_returns_paired_envelopes_without_ranking():
    candidates = []
    names = [f"static_{name}" for name in runtime.ANCHORS] + [f"optimizer_{name}" for name in runtime.ANCHORS]
    for index, name in enumerate(names):
        monthly_return = 0.001 + index * 0.0001
        ledger = [
            {"net_return": monthly_return, "turnover": 0.01, "trade_cost": 0.0001, "cash_weight": 0.1}
            for _ in range(122)
        ]
        candidates.append({"candidate": name, "eligible": True, "canonical_ledger": ledger})
    result = runtime._bootstrap_uncertainty(candidates, dataset_id="synthetic_lower_data_ten_candidate_v3_uncertainty_golden")
    assert result["replications_per_block_length"] == 20_000
    assert result["block_lengths"] == [6, 12, 24]
    assert result["strategy_rerun_inside_bootstrap"] is False
    assert result["winner"] is None and result["ranking"] is None
    assert set(result["candidate_intervals"]) == set(names)
    assert set(result["paired_optimizer_minus_static_intervals"]) == set(runtime.ANCHORS)
    assert set(result["candidate_intervals"][names[0]]) == set(runtime.BOOTSTRAP_METRICS)
