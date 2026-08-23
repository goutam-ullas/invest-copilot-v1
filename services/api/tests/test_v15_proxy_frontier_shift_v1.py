import math

import numpy as np
import pytest

from app.fund_policy.v15_proxy_frontier_shift_v1 import (
    disposition,
    match_risk_with_cash,
    performance_metrics,
    portfolio_returns,
    substitute_weights,
)


def test_substitution_is_one_for_one_and_funded():
    base = {"global_equity": .4, "nominal_bonds": .3, "cash": .3}
    result = substitute_weights(base, candidate="EFA", funding_sleeve="global_equity", candidate_weight=.2)
    assert result == {"global_equity": .2, "nominal_bonds": .3, "cash": .3, "EFA": .2}
    with pytest.raises(ValueError, match="funded"):
        substitute_weights(base, candidate="EFA", funding_sleeve="global_equity", candidate_weight=.5)


def test_portfolio_and_metrics_are_geometric_and_drawdown_aware():
    returns = {"a": [.1, -.1, .1], "b": [0, 0, 0]}
    values = portfolio_returns({"a": .5, "b": .5}, returns)
    assert np.allclose(values, [.05, -.05, .05])
    metrics = performance_metrics(values)
    assert metrics["observations"] == 3
    assert math.isclose(metrics["maximum_drawdown"], -.05)


def test_cash_scaling_matches_target_without_negative_cash():
    returns = {"risk": [.1, -.1, .08, -.08] * 12, "cash": [0.001] * 48}
    raw = {"risk": .8, "cash": .2}
    raw_values = portfolio_returns(raw, returns)
    target = float(np.std(raw_values, ddof=1) * math.sqrt(12)) * .75
    result = match_risk_with_cash(raw, returns, target)
    assert result["status"] == "MATCHED_RISK"
    assert result["weights"]["cash"] >= 0
    assert abs(result["annualized_volatility"] - target) <= .0025


def test_disposition_requires_return_and_tail_control_or_defense():
    base = {"annualized_geometric_return": .04, "maximum_drawdown": -.20, "monthly_expected_shortfall_5pct": -.08}
    assert disposition(
        base,
        {"annualized_geometric_return": .043, "maximum_drawdown": -.21, "monthly_expected_shortfall_5pct": -.081},
        matched_status="MATCHED_RISK",
    ) == "ADVANCE_EXACT_PRODUCT_DILIGENCE"
    assert disposition(
        base,
        {"annualized_geometric_return": .039, "maximum_drawdown": -.16, "monthly_expected_shortfall_5pct": -.075},
        matched_status="MATCHED_RISK",
    ) == "ADVANCE_DEFENSIVE_ROLE_ONLY"
    assert disposition(base, base, matched_status="MATCHED_RISK") == "NO_PROXY_FRONTIER_IMPROVEMENT"
