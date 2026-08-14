from __future__ import annotations

import copy

import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_risk_completion_d1a as d1a


SLEEVES = tuple(runtime.POLICY_SLEEVES)
STRESS = {
    "method": "fixed_linear_prior_shocks_not_empirically_calibrated",
    "maximum_candidate_loss": -0.2,
    "scenarios": {
        "global_equity_crash": dict(zip(SLEEVES, (-0.4, 0.08, 0.04, 0.0, -0.2, 0.0), strict=True)),
        "inflation_rate_shock": dict(zip(SLEEVES, (-0.2, -0.15, -0.08, 0.1, 0.2, 0.0), strict=True)),
        "stagflation": dict(zip(SLEEVES, (-0.25, -0.12, 0.0, 0.12, 0.2, 0.0), strict=True)),
        "liquidity_crisis": dict(zip(SLEEVES, (-0.35, 0.05, -0.05, -0.05, -0.2, 0.0), strict=True)),
    },
    "interpretation": "governance_survival_screen_not_probability_forecast_or_scenario_calibration",
}


def test_recovery_counts_completed_and_terminal_episodes():
    completed = d1a.recovery_diagnostic([-0.1, 1 / 9, 0.01])
    assert completed == {"longest_recovery_months": 2, "terminal_censored": False, "terminal_underwater_months": 0}
    censored = d1a.recovery_diagnostic([0.1, -0.2, 0.0])
    assert censored == {"longest_recovery_months": 2, "terminal_censored": True, "terminal_underwater_months": 2}


def paths(origins: list[str]):
    path = {
        "completed_origin_count": len(origins),
        "fund_returns": ["0.100000000000", "-0.200000000000", "0.050000000000", "0.020000000000"],
        "target_weights": [["1.000000000000", "0.000000000000", "0.000000000000", "0.000000000000", "0.000000000000", "0.000000000000"] for _ in origins],
    }
    return [copy.deepcopy(path) for _ in range(runtime.CANONICAL_VARIANT_COUNT)]


def test_candidate_ranges_stresses_windows_and_censoring():
    origins = ["2020-02-29", "2020-03-31", "2021-01-31", "2022-10-31"]
    result = d1a.analyze_candidate("candidate", origins, paths(origins), SLEEVES, STRESS)
    assert result["variant_count"] == 135
    assert result["recovery"]["terminal_censored_variant_count"] == 135
    assert result["fixed_stresses"]["global_equity_crash"]["worst_historical_target_return"] == {"lower": -0.4, "upper": -0.4}
    assert result["fixed_stresses"]["global_equity_crash"]["survives_maximum_candidate_loss_threshold"] is False
    assert result["historical_windows"]["pandemic"]["compounded_return"]["lower"] == pytest.approx(-0.12)
    assert result["historical_windows"]["inflation_rate_shock"]["compounded_return"]["upper"] == pytest.approx(0.071)


def test_incomplete_candidate_and_changed_contract_fail_closed():
    origins = ["2020-02-29", "2020-03-31", "2021-01-31", "2022-10-31"]
    incomplete = paths(origins)
    incomplete[0]["completed_origin_count"] = 3
    with pytest.raises(d1a.StrategicRiskCompletionError, match="incomplete"):
        d1a.analyze_candidate("candidate", origins, incomplete, SLEEVES, STRESS)
    changed = copy.deepcopy(STRESS)
    changed["scenarios"]["global_equity_crash"].pop(SLEEVES[0])
    with pytest.raises(d1a.StrategicRiskCompletionError, match="sleeve"):
        d1a.analyze_candidate("candidate", origins, paths(origins), SLEEVES, changed)


def test_semantically_identical_scenario_order_is_accepted():
    origins = ["2020-02-29", "2020-03-31", "2021-01-31", "2022-10-31"]
    reordered = copy.deepcopy(STRESS)
    reordered["scenarios"] = dict(reversed(list(reordered["scenarios"].items())))
    result = d1a.analyze_candidate("candidate", origins, paths(origins), SLEEVES, reordered)
    assert tuple(result["fixed_stresses"]) == d1a.SCENARIO_IDS
