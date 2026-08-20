from __future__ import annotations

import copy

from app.fund_policy import v22_layer1_rank3_managed_futures_intake as rank3


def _payload():
    return copy.deepcopy(rank3.load_rank3_intake())


def test_rank3_intake_receipt_is_valid_and_non_admitting():
    payload = _payload()
    summary = rank3.summarize_rank3_intake()

    assert rank3.validate_rank3_intake(payload) == ()
    assert summary["status"] == rank3.STATUS
    assert summary["rank3_research_lane"] == "d5_funded_managed_futures_successor:v1"
    assert summary["exact_product_selected"] is False
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False


def test_rank3_queue_selection_does_not_use_outcomes_or_select_products():
    payload = _payload()
    queue = payload["queue_selection"]

    assert queue["performance_or_outcome_data_used"] is False
    assert payload["policy"]["selection_basis_is_evidence_readiness_not_returns"] is True
    assert payload["rank3_candidate_class"]["exact_product_selected"] is False
    assert payload["rank3_candidate_class"]["deployable_weight"] == 0
    assert payload["quality_controls"]["both_subjects_remain_unselected"] is True


def test_managed_futures_subjects_have_short_history_and_non_executable_quotes():
    payload = _payload()
    records = {item["instrument_id"]: item for item in payload["instrument_data_fitness"]}

    assert set(records) == {"managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"}
    assert records["managed-futures-imgp-r-eur"]["adjusted_last_history"]["row_count"] > records["managed-futures-imgp-mfeh"]["adjusted_last_history"]["row_count"]
    assert all(
        item["adjusted_last_history"]["ten_year_history_met"] is False
        for item in records.values()
    )
    assert all(
        item["quote_bar_diagnostics"]["execution_gate_eligible"] is False
        for item in records.values()
    )
    assert records["managed-futures-imgp-mfeh"]["quote_bar_diagnostics"]["median_half_spread_bps"] > records["managed-futures-imgp-r-eur"]["quote_bar_diagnostics"]["median_half_spread_bps"]


def test_widened_authority_or_product_selection_is_rejected():
    payload = _payload()
    payload["authority"]["exact_product_selection"] = True
    payload["rank3_candidate_class"]["exact_product_selected"] = True
    payload["interpretation"]["exact_product_selected"] = True

    issues = rank3.validate_rank3_intake(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "exact_product_selected_forbidden" in issues
    assert "interpretation_exact_product_selected_must_be_false" in issues
