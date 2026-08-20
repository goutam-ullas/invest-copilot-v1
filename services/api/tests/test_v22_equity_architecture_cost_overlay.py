from __future__ import annotations

import copy

from app.fund_policy import v22_equity_architecture_cost_overlay as overlay


def _payload():
    return copy.deepcopy(overlay.load_cost_overlay())


def test_cost_overlay_receipt_is_valid_and_non_admitting():
    payload = _payload()
    summary = overlay.summarize_cost_overlay()

    assert overlay.validate_cost_overlay(payload) == ()
    assert summary["status"] == overlay.STATUS
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False
    assert summary["after_tax_candidate_ranking_made"] is False
    assert summary["candidate_weighted_median_half_spread_bps"] > 0
    assert summary["median_case_annualized_rebalance_drag_bps"] > 0


def test_tax_and_expense_boundaries_are_preserved():
    payload = _payload()
    tax = payload["tax_and_withholding_treatment"]

    assert tax["fund_expense_ratio_applied_bps_per_year"] == 0
    assert tax["owner_withholding_tax_applied_bps"] == 0
    assert tax["dutch_box3_tax_applied_to_returns_bps"] == 0
    assert tax["after_tax_candidate_ranking_authorized"] is False
    assert tax["specialist_confirmed"] is False
    assert payload["policy"]["fund_expense_ratio_not_double_deducted_from_adjusted_prices"] is True


def test_spread_overlay_keeps_quote_bars_non_executable():
    payload = _payload()
    spreads = payload["quote_bar_spread_diagnostics"]

    assert spreads["execution_gate_eligible"] is False
    assert len(spreads["instrument_summaries"]) == 5
    assert all(
        item["paired_common_quote_bar_observations"] == payload["panel"]["common_level_observations"]
        for item in spreads["instrument_summaries"]
    )
    assert payload["quality_controls"]["public_receipt_contains_raw_rows"] is False
    assert payload["quality_controls"]["spread_bars_marked_non_executable"] is True


def test_widened_authority_or_after_tax_ranking_is_rejected():
    payload = _payload()
    payload["authority"]["after_tax_candidate_ranking"] = True
    payload["tax_and_withholding_treatment"]["after_tax_candidate_ranking_authorized"] = True
    payload["interpretation"]["after_tax_candidate_ranking_made"] = True

    issues = overlay.validate_cost_overlay(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "after_tax_candidate_ranking_authorized" in issues
    assert "interpretation_after_tax_candidate_ranking_made_must_be_false" in issues
