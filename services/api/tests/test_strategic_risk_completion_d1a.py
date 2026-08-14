from __future__ import annotations

import copy
from types import SimpleNamespace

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
    repeated = d1a.recovery_diagnostic([-0.1, 1 / 9, -0.2, 0.25])
    assert repeated == {"longest_recovery_months": 2, "terminal_censored": False, "terminal_underwater_months": 0}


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


def test_variant_ranges_latest_weights_survival_boundary_and_tie_break():
    origins = ["2020-02", "2020-03", "2021-01", "2022-10"]
    variants = paths(origins)
    cash = ["0.000000000000"] * 5 + ["1.000000000000"]
    variants[0]["target_weights"][-1] = cash
    variants[0]["fund_returns"][0] = "0.200000000000"
    variants[1]["target_weights"] = [cash[:] for _ in origins]
    result = d1a.analyze_candidate("candidate", origins, variants, SLEEVES, STRESS)
    crash = result["fixed_stresses"]["global_equity_crash"]
    assert crash["worst_historical_target_return"] == {"lower": -0.4, "upper": 0.0}
    assert crash["latest_target_return"] == {"lower": -0.4, "upper": 0.0}
    assert crash["earliest_origin_at_candidate_worst"] == "2020-02"
    assert result["fixed_stresses"]["inflation_rate_shock"]["worst_historical_target_return"]["lower"] == -0.2
    assert result["fixed_stresses"]["inflation_rate_shock"]["survives_maximum_candidate_loss_threshold"] is True
    pandemic = result["historical_windows"]["pandemic"]["compounded_return"]
    assert pandemic["lower"] < pandemic["upper"]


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
    changed_value = copy.deepcopy(STRESS)
    changed_value["scenarios"]["global_equity_crash"][SLEEVES[0]] = -0.01
    with pytest.raises(d1a.StrategicRiskCompletionError, match="frozen"):
        d1a.analyze_candidate("candidate", origins, paths(origins), SLEEVES, changed_value)
    changed_threshold = copy.deepcopy(STRESS)
    changed_threshold["maximum_candidate_loss"] = -0.99
    with pytest.raises(d1a.StrategicRiskCompletionError, match="threshold"):
        d1a.analyze_candidate("candidate", origins, paths(origins), SLEEVES, changed_threshold)


def test_semantically_identical_scenario_order_is_accepted():
    origins = ["2020-02-29", "2020-03-31", "2021-01-31", "2022-10-31"]
    reordered = copy.deepcopy(STRESS)
    reordered["scenarios"] = dict(reversed(list(reordered["scenarios"].items())))
    result = d1a.analyze_candidate("candidate", origins, paths(origins), SLEEVES, reordered)
    assert tuple(result["fixed_stresses"]) == d1a.SCENARIO_IDS


def test_final_output_preserves_limitations_and_no_authority(monkeypatch):
    origins = ["2020-02", "2020-03", "2021-01", "2022-10"]
    monkeypatch.setattr(d1a.ledger_api, "validate_ledger", lambda _ledger: None)
    monkeypatch.setattr(d1a.ledger_api, "CANDIDATE_IDS", ("complete", "incomplete"))
    monkeypatch.setattr(d1a.ledger_api, "ORIGINS", tuple(origins))
    complete = paths(origins)
    incomplete = paths(origins)
    incomplete[0]["completed_origin_count"] = 3
    ledger = SimpleNamespace(
        manifest={"sleeve_order": list(SLEEVES)},
        path_records=tuple(complete + incomplete),
    )
    result = d1a.build_risk_completion(ledger, STRESS)
    assert [row["candidate_id"] for row in result["candidate_results"]] == ["complete"]
    assert result["ineligible_candidates"] == [{"candidate_id": "incomplete", "reason": "incomplete_variant_paths"}]
    assert result["portfolio_authority"] == "none"
    assert "D1B_conditional_bootstrap_not_yet_completed" in result["limitations"]
    assert "no_ranking_selection_or_Pareto_recomputation" in result["limitations"]
