from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_equity_architecture_ucits_fitness as fitness


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(fitness.load_fitness_receipt())


def test_fitness_receipt_is_valid_and_blocks_long_horizon():
    payload = _payload()
    summary = fitness.summarize_fitness_receipt()

    assert fitness.validate_fitness_receipt(payload) == ()
    assert summary["status"] == fitness.STATUS
    assert summary["instrument_count"] == 4
    assert summary["ten_year_history_met_count"] == 3
    assert summary["exact_short_overlap_eligible"] is True
    assert summary["all_exact_long_horizon_eligible"] is False
    assert summary["execution_liquidity_gate_pass_count"] == 0
    assert summary["capital_authority_present"] is False


def test_exus_short_history_is_explicit_and_not_silently_bridged():
    payload = _payload()
    exus = next(
        item for item in payload["instrument_fitness"]
        if item["instrument_id"] == fitness.EXUS_INSTRUMENT_ID
    )

    assert exus["fitness_status"] == "SHORT_EXACT_PRODUCT_HISTORY_ONLY"
    assert exus["adjusted_last_history"]["ten_year_history_met"] is False
    assert payload["short_history_rule"]["long_horizon_bridge_allowed_without_new_preregistration"] is False
    assert payload["panel_eligibility"]["all_exact_long_horizon_panel"]["status"] == "BLOCKED_EXUS_SHORT_EXACT_HISTORY"


def test_quote_diagnostics_are_not_execution_liquidity_evidence():
    payload = _payload()

    for item in payload["instrument_fitness"]:
        proxy = item["asynchronous_quote_bar_close_proxy"]
        assert proxy["paired_quote_observations"] >= 250
        assert proxy["execution_gate_eligible"] is False
        assert "invalid as quoted spread" in proxy["interpretation"]
    assert payload["aggregate_results"]["execution_liquidity_gate_pass_count"] == 0


def test_widened_authority_or_fake_backtest_is_rejected():
    payload = _payload()
    payload["authority"]["historical_candidate_backtest"] = True
    payload["aggregate_results"]["candidate_backtest_performed"] = True
    payload["aggregate_results"]["capital_authority_present"] = True

    issues = fitness.validate_fitness_receipt(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "aggregate_results_candidate_backtest_performed_differs" in issues
    assert "aggregate_results_capital_authority_present_differs" in issues


def test_raw_row_publication_boundary_is_enforced():
    payload = _payload()
    payload["private_data_boundary"]["public_receipt_contains_raw_rows"] = True

    issues = fitness.validate_fitness_receipt(payload)

    assert "public_receipt_contains_raw_rows_must_be_false" in issues
