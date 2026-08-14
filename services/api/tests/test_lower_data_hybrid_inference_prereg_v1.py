from __future__ import annotations

import json

from app.fund_policy import lower_data_hybrid_inference_prereg_v1 as policy


def test_lower_data_method_is_exact_results_blind_and_runtime_closed():
    assert policy.load_and_validate() == {
        "valid": True,
        "candidate_count": 15,
        "forward_evaluation_months": 122,
        "five_fold_equivalence": False,
        "above_10_percent_candidates_evaluated": True,
        "runtime_inference_authorized": False,
        "trades_authorized": False,
    }


def test_all_candidates_share_one_forward_window_and_no_tuning():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    timing = payload["sample_and_timing"]
    assert timing["all_candidate_families_use_identical_122_origin_window"] is True
    assert timing["parameter_tuning_family_switching_or_threshold_selection_from_122_outcomes"] is False
    assert payload["candidate_universe"]["candidate_addition_removal_or_relabeling_after_runtime_access"] is False


def test_options_above_current_mandate_are_researched_not_auto_selected():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    mandate = payload["Pareto_and_mandate"]
    assert mandate["above_10_percent_candidates_evaluated"] is True
    assert mandate["above_10_percent_disposition"] == "research_option_requires_separate_mandate_amendment"
    assert mandate["automatic_winner_or_single_utility_score"] is False


def test_no_runtime_policy_or_trade_authority():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert payload["authority"]["lower_data_method_preregistered"] is True
    assert all(
        value is False
        for key, value in payload["authority"].items()
        if key != "lower_data_method_preregistered"
    )
