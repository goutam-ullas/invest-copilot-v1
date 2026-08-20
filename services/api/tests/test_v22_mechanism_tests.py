from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import v22_mechanism_tests as mechanism_tests


pytestmark = pytest.mark.unit


def _payload():
    with mechanism_tests.DEFAULT_RESULTS_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_tmp(tmp_path, payload):
    path = tmp_path / "mechanism-tests.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_layer1_mechanism_tests_are_valid_no_capital_artifact():
    payload = _payload()
    summary = mechanism_tests.summarize_mechanism_tests()

    assert mechanism_tests.validate_mechanism_tests_artifact() == []
    assert summary["mechanism_count"] == 6
    assert summary["capital_authority_present"] is False
    assert summary["post_test_grade_counts"] == {
        "MEASURED_PRIOR_LOW": 4,
        "MEASURED_PRIOR_MEDIUM": 1,
        "SEED_PRIOR": 1,
    }
    assert summary["test_status_counts"] == {
        "INSUFFICIENT_DIRECT_DATA": 1,
        "MIXED_REGIME_DEPENDENT": 2,
        "PENALIZED_EXPRESSION_NOT_MECHANISM": 1,
        "RISK_MECHANISM_SUPPORTED_NOT_RETURN_EDGE": 1,
        "SUPPORTIVE_LIMITED": 1,
    }
    assert payload["authority"] == mechanism_tests.AUTHORITY
    assert payload["policy"] == mechanism_tests.POLICY
    assert payload["aggregate_results"]["candidate_admission_count"] == 0


def test_global_equity_and_duration_mechanism_metrics_are_grounded():
    by_id = {test["mechanism_id"]: test for test in _payload()["mechanism_tests"]}

    equity = by_id["mech-global-equity-risk-premium"]
    assert equity["test_status"] == "SUPPORTIVE_LIMITED"
    assert equity["post_test_mechanism_grade"] == "MEASURED_PRIOR_MEDIUM"
    assert equity["metrics"]["country_count"] == 16
    assert equity["metrics"]["country_positive_mean_excess_count"] == 16
    assert equity["metrics"]["ten_year_window_count"] == 2023
    assert equity["metrics"]["ten_year_equity_beats_bill_rate"] == pytest.approx(
        0.7988136431043006
    )

    duration = by_id["mech-duration-real-rate"]
    assert duration["test_status"] == "MIXED_REGIME_DEPENDENT"
    assert duration["metrics"]["eligible_country_count"] == 16
    assert duration["metrics"]["high_inflation_weaker_country_count"] == 16
    assert duration["metrics"]["bond_beats_equity_in_negative_equity_years_rate"] == pytest.approx(
        0.8305785123966942
    )
    assert duration["metrics"]["median_high_inflation_bond_real_return"] < 0
    assert duration["metrics"]["median_non_high_inflation_bond_real_return"] > 0


def test_real_assets_qv_trend_and_liquidity_results_keep_mixed_evidence_visible():
    by_id = {test["mechanism_id"]: test for test in _payload()["mechanism_tests"]}

    real_assets = by_id["mech-inflation-real-assets"]
    stagflation = real_assets["metrics"]["named_episode_total_returns"][
        "stagflation_1973_1974"
    ]
    assert stagflation["aqr_commodity_excess_return"] > 1.0
    assert stagflation["world_bank_gold_usd_price_change"] > 1.0
    assert stagflation["us_equity_total_return"] < 0.0
    assert real_assets["metrics"]["exhaustive_deepest_drawdowns"][
        "aqr_commodity_excess_return"
    ] < -0.8

    qv = by_id["mech-quality-value-profitability"]
    assert qv["test_status"] == "PENALIZED_EXPRESSION_NOT_MECHANISM"
    assert qv["metrics"]["qv_long_only_equal_weight_minus_cap_weight"][
        "annualized_active_return"
    ] > 0
    assert qv["metrics"]["custom_top50_expression_test"][
        "annualized_active_return"
    ] < 0
    assert qv["metrics"]["custom_top50_expression_test"][
        "falsification_passed"
    ] is False

    trend = by_id["mech-trend-following-managed-futures"]
    assert trend["test_status"] == "INSUFFICIENT_DIRECT_DATA"
    assert trend["metrics"]["direct_cross_asset_futures_trend_test_available"] is False

    liquidity = by_id["mech-liquidity-forced-selling-crowding"]
    assert liquidity["test_status"] == "RISK_MECHANISM_SUPPORTED_NOT_RETURN_EDGE"
    assert liquidity["metrics"]["overlap_area_count"] == 41
    assert (
        liquidity["metrics"]["overlap_real_house_price_and_credit_gap_observations"]
        == 5694
    )
    assert liquidity["metrics"]["credit_bust_observations"] == 1111
    assert liquidity["metrics"]["negative_real_house_price_yoy_rate_credit_bust"] > liquidity[
        "metrics"
    ]["negative_real_house_price_yoy_rate_non_bust"]


def test_mechanism_tests_reject_widened_authority_and_capital(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["authority"]["allocation"] = True
    payload["mechanism_tests"][0]["capital_authority"] = True
    path = _write_tmp(tmp_path, payload)

    issues = mechanism_tests.validate_mechanism_tests_artifact(path)

    assert "authority must exactly match V22 mechanism-test authority" in issues
    assert "mech-global-equity-risk-premium must not have capital authority" in issues
    assert "aggregate_results.candidate_admission_count mismatch" in issues


def test_input_reference_hashes_bind_mechanism_tests_to_source_artifacts(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["input_references"]["d4_deep_history_result"]["sha256"] = "0" * 64
    path = _write_tmp(tmp_path, payload)

    issues = mechanism_tests.validate_mechanism_tests_artifact(path)

    assert "input reference d4_deep_history_result sha256 mismatch" in issues
