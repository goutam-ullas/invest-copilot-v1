import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/PMO1-taxonomy-and-module-contract-v3-final-remediation-2026-08-11.json"


def value():
    return json.loads(PATH.read_text())


def test_bindings():
    for binding in value()["bindings"].values():
        path = ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_exact_reference_period_and_vintage_rules():
    rule = value()["exact_reference_period_replacement"]
    assert rule == {
        "origin_cutoff": "calendar_month_end_UTC",
        "monthly_series_reference_period": "latest_reference_calendar_month_R_not_after_origin_month_for_which_every_required_current_and_lagged_observation_has_exactly_one_ALFRED_realtime_interval_containing_the_origin_cutoff",
        "daily_series_reference_period": "latest_calendar_month_R_not_after_origin_month_with_a_required_last_or_last_shared_observation_date_not_after_origin_cutoff_and_exactly_one_ALFRED_realtime_interval_per_required_value_containing_origin_cutoff",
        "origin_vintage_selection": "select_only_the_unique_row_for_each_required_observation_whose_realtime_start_is_not_after_origin_cutoff_and_whose_realtime_end_is_not_before_origin_cutoff_reject_zero_or_multiple_rows",
        "origin_measure_period": "R", "target_reference_period": "R_plus_12_calendar_months",
        "resolution_cutoff": "target_reference_month_end_plus_120_calendar_days_UTC",
        "target_vintage_selection": "select_only_the_unique_row_for_each_required_target_observation_whose_realtime_interval_contains_the_resolution_cutoff_reject_zero_or_multiple_rows",
        "monthly_yoy_required_periods": ["R", "R_minus_12", "R_plus_12", "R"],
        "daily_target_selection": "last_available_or_last_shared_observation_date_inside_R_plus_12_known_by_resolution_cutoff",
        "no_same_month_release_assumption": True, "origin_R_and_origin_measure_written_into_claim": True,
        "later_revision_or_later_available_reference_period": "ignored_for_the_sealed_claim",
    }


def test_exact_claim_model_slots_and_missingness():
    artifact = value()
    slots = artifact["exact_claim_module_slots"]
    assert slots == {
        "growth_lower": {
            "C1_designated_single_module": ["M_growth_INDPRO"],
            "C2_fixed_linear_pool": ["M_growth_INDPRO", "M_credit_HYOAS", "M_real_yield"],
            "C3_log_opinion_pool": ["M_growth_INDPRO", "M_credit_HYOAS", "M_real_yield"],
        },
        "inflation_higher": {
            "C1_designated_single_module": ["M_inflation_CPI"],
            "C2_fixed_linear_pool": ["M_inflation_CPI", "M_real_yield"],
            "C3_log_opinion_pool": ["M_inflation_CPI", "M_real_yield"],
        },
        "credit_wider": {
            "C1_designated_single_module": ["M_credit_HYOAS"],
            "C2_fixed_linear_pool": ["M_credit_HYOAS", "M_real_yield"],
            "C3_log_opinion_pool": ["M_credit_HYOAS", "M_real_yield"],
        },
        "real_yield_higher": {
            "C1_designated_single_module": ["M_real_yield"],
            "C2_fixed_linear_pool": ["M_real_yield", "M_inflation_CPI"],
            "C3_log_opinion_pool": ["M_real_yield", "M_inflation_CPI"],
        },
    }
    module_union = {
        module
        for models in slots.values()
        for modules in models.values()
        for module in modules
    }
    assert module_union == {
        "M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield"
    }
    assert artifact["slot_rules"] == {
        "exact_claim_model_slot_map_may_change_after_feature_access": False,
        "debt_theme_market_confirmation_fiscal_liquidity_or_market_proxy_slots_in_initial_family": False,
        "C1_missing_primary_module": "abstain",
        "C2_missing_slot": "substitute_same_claim_training_only_matched_mask_climatology_and_keep_fixed_denominator",
        "C3_missing_slot": "identity_likelihood_one_keep_slot_and_no_subset_refit",
        "module_slot_admission": "an_unadmitted_or_underpowered_module_is_missing_even_if_values_exist",
    }


def test_complete_status_and_authority():
    artifact = value()
    assert artifact["complete_current_status"] == {
        "growth_available_origins": 0, "inflation_available_origins": 0,
        "credit_available_origins": 5, "real_yield_available_origins": 3,
        "stage_0_passing_modules": [], "historical_forecast_execution": False,
        "portfolio_translation": False, "active_weight": 0,
    }
    assert artifact["complete_authority"] == {
        "design_and_synthetic_testing": True,
        "feature_construction_after_clean_v3_review": True,
        "mask_only_power_assessment_after_clean_v3_review": True,
        "forecast_label_access": False, "portfolio_outcome_access": False,
        "module_or_candidate_admission": False, "portfolio_translation": False,
        "active_weight": False, "allocation": False, "deployment": False,
        "orders": False, "trades": False,
    }
