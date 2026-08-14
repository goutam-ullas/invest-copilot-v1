from __future__ import annotations

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


def _prior(covariance: np.ndarray) -> runtime._PriorEstimate:
    return runtime._PriorEstimate(
        observations=60,
        newey_west_lag=3,
        mean_mid=np.zeros(6),
        mean_half_width=np.full(6, 0.005),
        covariance=covariance,
        oas_alpha=1.0,
    )


def test_optimizer_upper_risk_boundary_is_inclusive(monkeypatch) -> None:
    units = (10, 2, 2, 2, 2, 2)
    covariance = np.eye(6) * 0.015
    monkeypatch.setattr(runtime, "estimate_nw_oas", lambda *_args, **_kwargs: _prior(covariance))
    monkeypatch.setattr(runtime, "grid_weight_units", lambda: (units,))
    accepted = runtime.optimizer_decision(
        np.zeros((60, 6)), tuple(unit * 0.05 for unit in units),
        "F1_defensive", runtime.OptimizerEstimationMode.primary_expanding,
    )
    assert accepted.status == "selected_research_target" and accepted.weight_units == units

    covariance[:] = np.eye(6) * 0.015000000001
    rejected = runtime.optimizer_decision(
        np.zeros((60, 6)), tuple(unit * 0.05 for unit in units),
        "F1_defensive", runtime.OptimizerEstimationMode.primary_expanding,
    )
    assert rejected.status == "origin_infeasible"


def test_optimizer_nonzero_lower_risk_boundary_is_exclusive(monkeypatch) -> None:
    units = (10, 2, 2, 2, 2, 2)
    weights = np.asarray(units, dtype=float) * 0.05
    covariance = np.eye(6) * 0.015
    monkeypatch.setattr(runtime, "estimate_nw_oas", lambda *_args, **_kwargs: _prior(covariance))
    monkeypatch.setattr(runtime, "grid_weight_units", lambda: (units,))
    exact = runtime.optimizer_decision(
        np.zeros((60, 6)), tuple(weights), "F2_balanced",
        runtime.OptimizerEstimationMode.primary_expanding,
    )
    assert exact.status == "origin_infeasible"

    covariance[:] = np.eye(6) * 0.015000000001
    above = runtime.optimizer_decision(
        np.zeros((60, 6)), tuple(weights), "F2_balanced",
        runtime.OptimizerEstimationMode.primary_expanding,
    )
    assert above.status == "selected_research_target"


def test_optimizer_exact_tie_prefers_lower_turnover_then_lexicographic_units(monkeypatch) -> None:
    lexicographic = (4, 8, 2, 2, 2, 2)
    other = (8, 4, 2, 2, 2, 2)
    covariance = np.eye(6) * 0.001
    prior = _prior(covariance)
    prior.mean_mid[:] = 0.005
    prior.mean_half_width[:] = 0.005
    monkeypatch.setattr(runtime, "estimate_nw_oas", lambda *_args, **_kwargs: prior)
    monkeypatch.setattr(runtime, "grid_weight_units", lambda: (other, lexicographic))
    midpoint = tuple((a + b) * 0.025 for a, b in zip(lexicographic, other))
    decision = runtime.optimizer_decision(
        np.zeros((60, 6)), midpoint, "F1_defensive",
        runtime.OptimizerEstimationMode.primary_expanding,
    )
    assert decision.status == "selected_research_target"
    assert decision.weight_units == lexicographic


def test_optimizer_exact_objective_tie_prefers_lower_turnover_before_lexicographic(monkeypatch) -> None:
    lexicographic_but_far = (4, 8, 2, 2, 2, 2)
    closer = (8, 4, 2, 2, 2, 2)
    prior = _prior(np.eye(6) * 0.001)
    prior.mean_mid[:] = 0.005
    prior.mean_half_width[:] = 0.005
    monkeypatch.setattr(runtime, "estimate_nw_oas", lambda *_args, **_kwargs: prior)
    monkeypatch.setattr(runtime, "grid_weight_units", lambda: (lexicographic_but_far, closer))
    monkeypatch.setattr(runtime, "BASE_TRADE_COST_BPS", (0.0,) * 6)
    pretrade = tuple(unit * 0.05 for unit in closer)
    decision = runtime.optimizer_decision(
        np.zeros((60, 6)), pretrade, "F1_defensive",
        runtime.OptimizerEstimationMode.primary_expanding,
    )
    assert decision.status == "selected_research_target"
    assert decision.weight_units == closer
    assert decision.turnover == 0.0
