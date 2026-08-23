from __future__ import annotations

import math

import pytest

from app.fund_policy.v16_adaptive_frontier import (
    SLEEVES,
    adaptive_readiness,
    apply_defensive_step,
    continuous_pressure,
    fixed_risk_diagnostics,
    interpolate_weights,
)


def weights(equity: float) -> dict[str, float]:
    rest = (1.0 - equity) / 5.0
    return dict(zip(SLEEVES, (equity, rest, rest, rest, rest, rest), strict=True))


def test_interpolation_is_long_only_and_self_funding() -> None:
    left = dict(reversed(tuple(weights(0.4).items())))
    result = interpolate_weights(left, weights(0.6))
    assert result["global_equity"] == pytest.approx(0.5)
    assert math.fsum(result.values()) == pytest.approx(1.0)
    assert min(result.values()) >= 0


def test_interpolation_rejects_wrong_sleeves() -> None:
    with pytest.raises(ValueError, match="sleeve"):
        interpolate_weights({"global_equity": 1.0}, {"global_equity": 1.0})


def test_continuous_pressure_uses_two_quarter_lag_and_emits_no_probability() -> None:
    rows = [
        {"month": "2025-12", "information_cutoff": "2026-01-01", "state": "a", "scores": {"short_growth_score": -1.0, "persistent_growth_score": -1.0, "inflation_gap_score": 0.0, "inflation_trend_score": 0.0}},
        {"month": "2026-03", "information_cutoff": "2026-04-01", "state": "b", "scores": {"short_growth_score": 0.0, "persistent_growth_score": 0.0, "inflation_gap_score": 0.5, "inflation_trend_score": 0.5}},
        {"month": "2026-06", "information_cutoff": "2026-07-01", "state": "c", "scores": {"short_growth_score": 1.0, "persistent_growth_score": 1.0, "inflation_gap_score": 1.0, "inflation_trend_score": 1.0}},
    ]
    result = continuous_pressure(rows)
    assert result["growth"]["two_quarter_change"] == pytest.approx(2 * math.tanh(0.5))
    assert result["inflation"]["two_quarter_change"] == pytest.approx(math.tanh(0.5))
    assert result["transition_intensity"] == pytest.approx(math.hypot(2 * math.tanh(0.5), math.tanh(0.5)) / 2)
    assert result["probability_interpretation_permitted"] is False


def test_adaptive_readiness_fails_closed() -> None:
    result = adaptive_readiness(("growth", "inflation"), confirmations=2)
    assert result["status"] == "ABSTAIN_INCOMPLETE_RISK_STATE"
    assert result["target_weights_emitted"] is False
    assert "rates" in result["missing_dimensions"]


def test_adaptive_readiness_requires_persistence() -> None:
    result = adaptive_readiness(("growth", "inflation", "rates", "credit_liquidity", "stock_bond_dependence"), confirmations=1)
    assert result["status"] == "ABSTAIN_INCOMPLETE_RISK_STATE"


def test_adaptive_readiness_requires_contract_and_checks() -> None:
    dimensions = ("growth", "inflation", "rates", "credit_liquidity", "stock_bond_dependence")
    blocked = adaptive_readiness(dimensions, confirmations=2)
    assert blocked["status"] == "ABSTAIN_INCOMPLETE_RISK_STATE"
    ready = adaptive_readiness(dimensions, confirmations=2, pit_bound=True, template_preregistered=True, risk_checks_available=True)
    assert ready["status"] == "READY_FOR_HISTORICAL_TEMPLATE_TEST"


def test_defensive_step_keeps_equity_fixed() -> None:
    anchor = weights(0.5)
    changes = dict(zip(SLEEVES, (0.0, -0.01, 0.01, 0.0, 0.0, 0.0), strict=True))
    result = apply_defensive_step(anchor, changes)
    assert result["global_equity"] == anchor["global_equity"]
    assert math.fsum(result.values()) == pytest.approx(1.0)


def test_defensive_step_rejects_equity_timing() -> None:
    anchor = weights(0.5)
    changes = dict(zip(SLEEVES, (0.01, -0.01, 0.0, 0.0, 0.0, 0.0), strict=True))
    with pytest.raises(ValueError, match="equity"):
        apply_defensive_step(anchor, changes)


def test_defensive_step_rejects_excess_turnover() -> None:
    anchor = weights(0.5)
    changes = dict(zip(SLEEVES, (0.0, -0.03, 0.03, 0.0, 0.0, 0.0), strict=True))
    with pytest.raises(ValueError, match="cap"):
        apply_defensive_step(anchor, changes)


def test_fixed_risk_diagnostics_enforces_duration_and_displacement() -> None:
    anchor = weights(0.5)
    changes = dict(zip(SLEEVES, (0.0, -0.01, 0.01, 0.0, 0.0, 0.0), strict=True))
    candidate = apply_defensive_step(anchor, changes)
    covariance = [[0.01 if i == j else 0.0 for j in range(6)] for i in range(6)]
    beta = dict(zip(SLEEVES, (1.0, 0.1, 0.1, 0.0, 0.2, 0.0), strict=True))
    equal_duration = dict(zip(SLEEVES, (0.0, 7.0, 7.0, 0.0, 0.0, 0.0), strict=True))
    assert fixed_risk_diagnostics(anchor, candidate, covariance, beta, equal_duration)["passed"]
    different_duration = dict(equal_duration)
    different_duration["inflation_linked_bonds"] = 20.0
    result = fixed_risk_diagnostics(anchor, candidate, covariance, beta, different_duration)
    assert result["passed"] is False
    assert result["checks"]["duration"] is False


def test_fixed_risk_diagnostics_enforces_other_risk_invariants() -> None:
    anchor = weights(0.5)
    candidate = dict(anchor)
    candidate["nominal_bonds"] -= 0.01
    candidate["inflation_linked_bonds"] += 0.01
    covariance = [[0.01 if i == j else 0.0 for j in range(6)] for i in range(6)]
    duration = dict.fromkeys(SLEEVES, 0.0)

    high_beta = dict.fromkeys(SLEEVES, 0.0)
    high_beta["inflation_linked_bonds"] = 1.0
    beta_result = fixed_risk_diagnostics(anchor, candidate, covariance, high_beta, duration)
    assert beta_result["checks"]["equity_beta"] is False

    high_vol = [row[:] for row in covariance]
    high_vol[2][2] = 1.0
    vol_result = fixed_risk_diagnostics(anchor, candidate, high_vol, dict.fromkeys(SLEEVES, 0.0), duration)
    assert vol_result["checks"]["volatility"] is False

    far_candidate = dict(anchor)
    far_candidate["nominal_bonds"] -= 0.07
    far_candidate["cash"] += 0.07
    displacement = fixed_risk_diagnostics(anchor, far_candidate, covariance, dict.fromkeys(SLEEVES, 0.0), duration)
    assert displacement["checks"]["cumulative_displacement"] is False

    asymmetric = [row[:] for row in covariance]
    asymmetric[0][1] = 0.001
    with pytest.raises(ValueError, match="symmetric"):
        fixed_risk_diagnostics(anchor, candidate, asymmetric, dict.fromkeys(SLEEVES, 0.0), duration)

    negative = [row[:] for row in covariance]
    negative[0][0] = -0.01
    with pytest.raises(ValueError, match="diagonal"):
        fixed_risk_diagnostics(anchor, candidate, negative, dict.fromkeys(SLEEVES, 0.0), duration)


def test_continuous_pressure_rejects_irregular_quarters() -> None:
    rows = [
        {"month": month, "information_cutoff": "2026-01-01", "scores": {"short_growth_score": 0, "persistent_growth_score": 0, "inflation_gap_score": 0, "inflation_trend_score": 0}}
        for month in ("2025-12", "2026-04", "2026-06")
    ]
    with pytest.raises(ValueError, match="quarters"):
        continuous_pressure(rows)
