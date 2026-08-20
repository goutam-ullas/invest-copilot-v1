from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_equity_architecture_overlap_utility as utility


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(utility.load_overlap_utility())


def test_overlap_utility_receipt_is_valid_and_non_admitting():
    payload = _payload()
    summary = utility.summarize_overlap_utility()

    assert utility.validate_overlap_utility(payload) == ()
    assert summary["status"] == utility.STATUS
    assert summary["common_return_intervals"] >= 252
    assert summary["candidate_admission_granted"] is False
    assert summary["capital_authority_present"] is False
    assert payload["interpretation"]["long_horizon_claim_made"] is False


def test_methodology_preserves_exact_overlap_and_gross_boundary():
    payload = _payload()

    assert payload["policy"]["exact_overlap_only"] is True
    assert payload["policy"]["exus_bridge_not_used"] is True
    assert payload["methodology"]["cost_tax_withholding_treatment"] == "gross_of_cost_tax_and_withholding"
    assert sum(payload["methodology"]["candidate_weights_percent"].values()) == pytest.approx(100)
    assert payload["panel"]["window_status"] == "SHORT_EXACT_OVERLAP_ONLY_NOT_LONG_HORIZON"


def test_widened_authority_or_fake_admission_is_rejected():
    payload = _payload()
    payload["authority"]["candidate_admission"] = True
    payload["interpretation"]["candidate_admission_granted"] = True

    issues = utility.validate_overlap_utility(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "interpretation_candidate_admission_granted_must_be_false" in issues


def test_benchmark_binding_must_remain_spyi():
    payload = _payload()
    payload["benchmark_binding"]["instrument_id"] = "other"
    payload["panel"]["benchmark_instrument_id"] = "other"

    issues = utility.validate_overlap_utility(payload)

    assert "benchmark_instrument_id_invalid" in issues
    assert "panel_benchmark_instrument_invalid" in issues
