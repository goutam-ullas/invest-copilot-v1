from __future__ import annotations

import pytest

from app.fund_policy import strategic_owner_options_v1 as options


def metrics(return_value: float, volatility: float, cost: float = 0.001):
    return [{
        "pre_tax_nominal_geometric_return": return_value,
        "annualized_volatility": volatility,
        "maximum_drawdown_magnitude": volatility * 2,
        "expected_shortfall_5pct": volatility / 2,
        "annualized_turnover": volatility,
        "annualized_trading_cost": cost,
    } for _ in range(135)]


def test_conservative_bounds_and_roles_are_deterministic():
    low = options.summarize_candidate("low", metrics(0.03, 0.05))
    target = options.summarize_candidate("target", metrics(0.05, 0.08))
    high = options.summarize_candidate("high", metrics(0.08, 0.13))
    result = options.build_options([low, target, high], [])
    assert result["pareto_candidate_ids"] == ["high", "low", "target"]
    assert [row["candidate_id"] for row in result["role_options"]] == ["low", "target", "high"]
    assert result["role_options"][-1]["role"] == "highest_observed_frontier_volatility"
    assert result["role_options"][-1]["mandate_bucket"] == "mandate_amendment_required"
    assert all("mandate_bucket" in row for row in result["candidate_summaries"])
    assert result["portfolio_authority"] == "none"


def test_dominance_uses_lower_return_and_upper_risk():
    left_metrics = metrics(0.06, 0.07)
    right_metrics = metrics(0.05, 0.08)
    left_metrics[0]["pre_tax_nominal_geometric_return"] = 0.055
    left_metrics[1]["annualized_volatility"] = 0.075
    left = options.summarize_candidate("left", left_metrics)
    right = options.summarize_candidate("right", right_metrics)
    assert left["conservative_scores"]["pre_tax_nominal_geometric_return"] == 0.055
    assert left["conservative_scores"]["annualized_volatility"] == 0.075
    assert options.dominates(left, right)


def test_incomplete_or_nonfinite_evidence_fails_closed():
    with pytest.raises(options.StrategicOwnerOptionsError, match="incomplete"):
        options.summarize_candidate("x", metrics(0.03, 0.05)[:-1])
    bad = metrics(0.03, 0.05)
    bad[0]["annualized_volatility"] = float("nan")
    with pytest.raises(options.StrategicOwnerOptionsError, match="metric"):
        options.summarize_candidate("x", bad)
