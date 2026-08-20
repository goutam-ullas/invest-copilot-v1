from app.fund_policy.hf_v16_absolute_return_census import assess_feasibility


def _complete():
    return {
        "price_panel_status": "verified",
        "corporate_action_status": "verified",
        "eur_fx_status": "verified",
        "forecast_input_status": "verified",
        "sector_membership_status": "verified",
        "frozen_origin_count": 79,
        "origins_with_eligible_names": 79,
        "missing_eligible_origins": [],
    }


def test_complete_metadata_panel_is_feasible():
    result = assess_feasibility(_complete())
    assert result["verdict"] == "FEASIBLE_FOR_FROZEN_CONSTRUCTION"
    assert result["blockers"] == []
    assert result["outcome_values_opened"] is False


def test_missing_requirements_fail_closed_without_feature_substitution():
    coverage = _complete()
    coverage.update({
        "eur_fx_status": "candidate_source_found_not_origin_verified",
        "sector_membership_status": "unassessed_historical_membership",
        "origins_with_eligible_names": 78,
        "missing_eligible_origins": ["2025-07-31"],
    })
    result = assess_feasibility(coverage)
    assert result["verdict"] == "DATA_BLOCKED_STOP"
    assert result["blockers"] == [
        "pit_eur_fx", "pit_sector_membership", "all_frozen_origins_mature",
    ]


def test_recent_forecast_archive_does_not_claim_historical_pit_inputs():
    coverage = _complete()
    coverage["forecast_input_status"] = "candidate_sources_found_not_common_sample_verified"
    result = assess_feasibility(coverage)
    assert result["gates"]["pit_forecast_inputs"] is False


def test_truthy_strings_and_negative_counts_do_not_pass_strict_gates():
    coverage = _complete()
    coverage["price_panel_status"] = True
    coverage["frozen_origin_count"] = "79"
    coverage["origins_with_eligible_names"] = -1
    result = assess_feasibility(coverage)
    assert result["gates"]["pit_price_outcome_panel"] is False
    assert result["gates"]["all_frozen_origins_mature"] is False
    coverage = _complete()
    coverage["origins_with_eligible_names"] = 79.0
    assert assess_feasibility(coverage)["gates"]["all_frozen_origins_mature"] is False
