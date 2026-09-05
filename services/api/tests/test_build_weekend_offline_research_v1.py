from __future__ import annotations

from scripts.build_weekend_offline_research_v1 import build_result


def test_weekend_package_preserves_evidence_boundaries():
    result = build_result()
    assert result["authority"]["trades"] is False
    assert result["qv"]["construction"]["smallest_tracking_candidate"] == 200
    assert result["qv"]["historical_active_return"]["zero_inside_interval"] is True
    assert len(result["qv"]["configuration_economics"]) == 12
    assert result["regional_equity"]["disposition"] == "SHORT_WINDOW_TRIAGE_ONLY_NO_SUPERIORITY_CLAIM"
    assert result["managed_futures"]["higher_return_frontier_shift_established"] is False
    assert result["managed_futures"]["exact_product_public_document_findings"]["ongoing_cost_percent_per_year"] == 0.60
    assert result["pmo1"]["disposition"] == "SCIENCE_RUN_COMPLETE_NO_TIMING_ADMISSION"
    assert result["d7"]["frontier_rows_found"] == 7


def test_entry_cost_recovery_math_is_positive_and_bounded():
    rows = build_result()["qv"]["configuration_economics"]
    assert all(row["historical_cagr_uplift_bps_per_year"] > 0 for row in rows)
    assert all(0 < row["historical_uplift_years_to_recover_entry_cost"] < 1 for row in rows)
