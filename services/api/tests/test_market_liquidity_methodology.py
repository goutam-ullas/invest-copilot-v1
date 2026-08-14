"""Adversarial tests for the no-results market-liquidity method proposal."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from pathlib import Path

import pytest

from app.fund_policy.market_liquidity_methodology import (
    ANCHOR_INSTRUMENT_IDS,
    AUTHORITY,
    BLOCKERS,
    EXPECTED_CANONICAL_HASH,
    EXPECTED_STATUS,
    FIXED_COLLATERAL_CLASSES,
    PROPOSAL_PATH,
    REPOSITORY_BINDINGS,
    ROSTER,
    UNAVAILABLE_DATA_ARCHIVES,
    canonical_hash,
    composite_level_change,
    equal_two_leg_composite,
    fixed_six_panel_daily_median,
    fixed_three_class_haircut_level,
    monthly_full_panel_median,
    paired_proportional_quote_spread,
    prior_month_sample_zscore,
    same_regime_prior_window_permitted,
    validate_market_liquidity_proposal,
    validate_repository_bindings,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def proposal() -> dict:
    return json.loads((REPO_ROOT / PROPOSAL_PATH).read_text(encoding="utf-8"))


def test_repository_artifact_matches_exact_no_results_contract(proposal):
    result = validate_market_liquidity_proposal(proposal)

    assert canonical_hash(proposal) == EXPECTED_CANONICAL_HASH
    assert result == {
        "valid": True,
        "methodology_version": "stage3-market-liquidity-methodology:v1",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "content_hash": EXPECTED_CANONICAL_HASH,
        "status": EXPECTED_STATUS,
        "admission_authorized": False,
        "historical_pit_authorized": False,
        "provider_data_retrieved": False,
        "database_mutated": False,
        "blockers": BLOCKERS,
    }
    assert proposal["scope"]["unit"] == "standard_score"
    assert "method_complete" not in proposal["preregistration"]["status"]


def test_repository_bindings_match_exact_existing_artifacts(proposal):
    assert proposal["source_audit"]["repository_bindings"] == REPOSITORY_BINDINGS
    validate_repository_bindings()
    for binding in REPOSITORY_BINDINGS.values():
        assert (
            hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest()
            == binding["file_sha256"]
        )


def test_missing_repository_binding_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="repository binding missing"):
        validate_repository_bindings(tmp_path)


def test_quote_panel_is_exact_fixed_six_anchor_measurement_panel(proposal):
    configured = json.loads(
        (
            REPO_ROOT
            / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
        ).read_text()
    )
    configured_roster = [
        {
            key: item[key]
            for key in (
                "instrument_id",
                "sleeve",
                "isin",
                "con_id",
                "symbol",
                "primary_exchange",
            )
        }
        for item in configured["instruments"][:6]
    ]

    assert proposal["quote_spread_leg"]["roster"] == ROSTER == configured_roster
    assert len(ROSTER) == 6
    assert {item["instrument_id"] for item in ROSTER} == {
        "global-equity-spdr-acwi-imi-acc",
        "cash-xtrackers-eur-overnight-1c",
        "inflation-bonds-ishares-eur-linked",
        "nominal-government-bonds-ishares-core-eur",
        "gold-ishares-physical-gold-etc",
        "commodities-ishares-diversified-swap-de",
    }
    leg = proposal["quote_spread_leg"]
    assert leg["panel_policy"].endswith("not_a_holdings_or_complete_candidate_roster")
    assert [item["instrument_id"] for item in leg["excluded_owner_candidates"]] == [
        "managed-futures-imgp-mfeh",
        "managed-futures-imgp-r-eur",
    ]
    assert all(
        "paper_only" in item["reason"] for item in leg["excluded_owner_candidates"]
    )


def test_quote_source_is_private_owner_only_and_nonportable(proposal):
    source = proposal["source_audit"]["ibkr"]
    assert (
        source["permitted_use"]
        == "private_noncommercial_research_for_this_owner_mandate_only"
    )
    assert source["portable_to_other_owner_mandates"] is False
    assert source["raw_data_publication_permitted"] is False
    assert source["canonical_shared_database_publication_permitted"] is False
    assert source["required_series"] == ["BID", "ASK"]
    assert source["historical_as_known_capture_established"] is False
    assert source["simultaneous_executable_quote_established"] is False


def test_quote_pairing_formula_and_invalidity_rules_are_exact(proposal):
    pairing = proposal["quote_spread_leg"]["daily_pairing"]
    assert pairing["field"] == "close"
    assert pairing["pair_key"] == ["instrument_id", "observation_date"]
    assert pairing["formula"] == (
        "mid=(ask_close+bid_close)/2;proportional_spread=(ask_close-bid_close)/mid"
    )
    assert pairing["reject_if"] == [
        "BID_or_ASK_bar_missing",
        "BID_or_ASK_close_nonfinite",
        "BID_or_ASK_close_nonpositive",
        "ask_close_less_than_or_equal_to_bid_close",
        "mid_nonfinite_or_nonpositive",
        "pair_contract_metadata_differs",
    ]
    assert pairing["crossed_quote_repair_permitted"] is False
    assert pairing["one_side_fallback_permitted"] is False


def test_quote_aggregation_requires_every_symbol_then_robust_month(proposal):
    daily = proposal["quote_spread_leg"]["daily_roster_aggregation"]
    monthly = proposal["quote_spread_leg"]["monthly_aggregation"]

    assert (
        daily["rule"]
        == "median_of_all_six_valid_anchor_instrument_proportional_spreads"
    )
    assert daily["all_panel_symbols_required"] is True
    assert daily["symbol_weight_renormalization_permitted"] is False
    assert daily["stale_value_carry_permitted"] is False
    assert monthly["rule"] == "median_of_valid_full_roster_daily_spread_levels"
    assert monthly["minimum_valid_full_roster_days"] == 15
    assert monthly["minimum_expected_common_trading_day_coverage"] == {
        "numerator": 4,
        "denominator": 5,
    }
    assert monthly["calendar_source_manifest_required"] is True
    assert monthly["interpolation_permitted"] is False
    assert monthly["winsorization_permitted"] is False


def test_quote_known_by_blocker_is_not_cleared(proposal):
    leg = proposal["quote_spread_leg"]
    assert leg["known_by_rule"].startswith("every_daily_BID_and_ASK_bar")
    assert leg["current_acquisition_satisfies_historical_known_by_rule"] is False
    assert (
        "IBKR_historical_BID_ASK_actual_available_at_lineage_not_established"
        in BLOCKERS
    )
    assert (
        "IBKR_daily_BID_ASK_bars_do_not_establish_simultaneous_executable_quotes_or_depth"
        in BLOCKERS
    )


def test_haircut_classes_are_fixed_direct_and_equal_weighted(proposal):
    haircut = proposal["financing_haircut_leg"]
    assert haircut["fixed_collateral_classes"] == FIXED_COLLATERAL_CLASSES
    assert [item["exact_workbook_label"] for item in FIXED_COLLATERAL_CLASSES] == [
        "Corporates Investment Grade",
        "Corporates Non Investment Grade",
        "Equities",
    ]
    assert all(
        item["weight"] == {"numerator": 1, "denominator": 3}
        for item in FIXED_COLLATERAL_CLASSES
    )
    assert (
        "International_Securities_or_Other" in haircut["class_selection_justification"]
    )
    assert haircut["monthly_level"]["all_three_fixed_classes_required"] is True
    assert haircut["monthly_level"]["class_weight_renormalization_permitted"] is False


def test_haircut_continuity_is_required_but_not_claimed(proposal):
    continuity = proposal["financing_haircut_leg"]["continuity_contract"]
    assert continuity == {
        "required_start_month": "2010-05",
        "required_frequency": "one_independently_published_monthly_median_per_class",
        "every_calendar_month_required": True,
        "withheld_or_missing_median_invalid": True,
        "continuity_verified_from_raw_workbooks": False,
        "carried_value_counts_as_observation": False,
        "reported_unbound_local_review": {
            "pre_workbook_dates_each_class": 180,
            "post_workbook_dates_each_class": 20,
            "non_null_medians_every_date": True,
            "requires_separate_hash_bound_overlay": True,
        },
    }
    assert (
        "retrieved_NYFed_workbooks_and_reported_continuity_not_hash_bound_in_this_proposal"
        in BLOCKERS
    )


def test_release_availability_requires_actual_archived_publication(proposal):
    release = proposal["financing_haircut_leg"]["release_availability"]
    assert release["actual_publication_timestamp_required"] is True
    assert (
        release[
            "scheduled_eleventh_business_day_is_metadata_not_a_substitute_for_actual_publication_timestamp"
        ]
        is True
    )
    assert release["latest_revised_workbook_may_not_backdate_availability"] is True
    assert release["release_revision_and_raw_payload_hash_lineage_required"] is True
    assert release["carried_value_permitted"] is False


def test_may_2024_reclassification_does_not_change_fixed_classes(proposal):
    method_break = proposal["financing_haircut_leg"]["method_breaks"]["may_2024"]
    assert method_break == {
        "official_change": "non_US_sovereign_debt_reclassified_from_International_Securities_to_Other",
        "selected_classes_affected": False,
        "treatment": "retain_selected_class_series_only_if_exact_class_labels_definitions_and_values_remain_directly_reported;never_map_International_Securities_or_Other_into_selected_classes",
        "standardization_window_reset": False,
    }


def test_november_2025_filtering_is_a_hard_regime_reset(proposal):
    method_break = proposal["financing_haircut_leg"]["method_breaks"]["november_2025"]
    assert method_break == {
        "official_change": "Federal_Reserve_trades_Sponsored_GC_trades_and_alternative_financing_trades_filtered_out",
        "selected_population_potentially_affected": True,
        "treatment": "hard_regime_break_no_splice_backcast_bridge_or_cross_regime_standardization",
        "post_break_regime_start_month": "2025-11",
        "standardization_window_reset": True,
        "pre_break_observations_permitted_in_post_break_120_month_window": False,
        "current_post_break_factor_output_permitted": False,
        "post_break_output_condition": "exactly_120_prior_valid_post_break_months_required_before_first_post_break_standardized_haircut_value",
    }
    assert (
        "November_2025_population_break_requires_120_post_break_prior_months_under_this_no_bridge_v1_contract"
        in BLOCKERS
    )


def test_external_workbook_observations_are_metadata_only(proposal):
    source = proposal["source_audit"]["new_york_fed"]
    assert source["official_history_start"] == "2010-05"
    assert (
        source["coverage_boundary"]
        == "US_tri_party_repo_only_not_bilateral_or_the_entire_US_repo_market"
    )
    assert source["workbook_rows_inspected"] is False
    assert source["provider_extraction_performed"] is False
    assert source["database_mutation_performed"] is False
    unbound = source["post_proposal_local_review_not_bound"]
    assert unbound["status"] == (
        "reported_observation_requires_separate_hash_bound_retrieval_overlay"
    )
    assert unbound["pre_november_2025_distinct_dates"] == 180
    assert unbound["post_november_2025_distinct_dates"] == 20
    assert unbound["changes_source_or_pit_authority"] is False
    metadata = source["http_head_metadata_only"]
    assert [item["content_length_bytes"] for item in metadata] == [
        439002,
        215434,
        172469,
    ]
    assert all(item["sha256"] is None for item in metadata)
    assert all(item.get("raw_bytes_retrieved", False) is False for item in metadata[:2])


def test_standardization_is_separate_prior_120_and_same_regime(proposal):
    standardization = proposal["standardization"]
    assert standardization["applied_separately_to"] == [
        "owner_six_anchor_panel_quote_spread_monthly_level",
        "US_tri_party_repo_risk_collateral_haircut_monthly_level",
    ]
    assert standardization["window"] == (
        "exactly_120_consecutive_prior_valid_monthly_observations_for_the_same_leg_contract_and_method_regime"
    )
    assert standardization["current_month_in_window"] is False
    assert standardization["future_observations_permitted"] is False
    assert standardization["carried_values_permitted"] is False
    assert (
        standardization["estimator"]
        == "arithmetic_mean_and_sample_standard_deviation_n_minus_1"
    )
    assert standardization["winsorization_permitted"] is False
    assert standardization["clipping_permitted"] is False


def test_composite_is_equal_weighted_only_when_both_legs_exist(proposal):
    composite = proposal["composite_and_factor"]
    assert composite["weights"] == {
        "quote_spread_leg": {"numerator": 1, "denominator": 2},
        "financing_haircut_leg": {"numerator": 1, "denominator": 2},
    }
    assert composite["level_formula"] == (
        "market_liquidity_stress_level_t=(z_quote_spread_t+z_financing_haircut_t)/2"
    )
    assert composite["factor_formula"] == (
        "market_liquidity_composite_level_change_t=market_liquidity_stress_level_t-market_liquidity_stress_level_t_minus_1"
    )
    assert composite["both_standardized_legs_required"] is True
    assert composite["one_leg_fallback_permitted"] is False
    assert composite["weight_renormalization_permitted"] is False
    assert composite["v1_output_scope"] == (
        "no_usable_prebreak_or_current_composite_output_and_prospective_paper_only_until_nested_burn_in_is_satisfied"
    )
    limitation = proposal["critical_sample_limitation"]
    assert limitation["pre_November_2025_two_leg_composite_exists"] is False
    assert limitation["first_post_break_standardized_haircut_and_composite_level_no_earlier_than_approximately"] == "2035-11"
    assert limitation["first_composite_level_change_no_earlier_than_approximately"] == "2035-12"
    assert limitation["eligible_episode_selection_not_before_approximately"] == "2045-12"
    assert limitation["v1_current_disposition"] == "uncalibratable_not_merely_awaiting_publication_lineage"
    assert composite["earlier_current_output_requires"] == (
        "separately_versioned_owner_approved_semantic_redesign_with_independent_review"
    )


def test_missingness_abstains_without_imputation_or_partial_values(proposal):
    missingness = proposal["missingness"]
    assert missingness["imputation_permitted"] is False
    assert missingness["partial_roster_permitted"] is False
    assert missingness["partial_haircut_class_set_permitted"] is False
    assert missingness["partial_composite_permitted"] is False
    assert missingness["missing_output"] == "abstain_no_factor_value"


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["quote_spread_leg"]["roster"].pop(),
        lambda value: value["quote_spread_leg"]["roster"].append(
            {
                "instrument_id": "managed-futures-imgp-r-eur",
                "sleeve": "managed_futures",
                "isin": "LU2951555403",
                "con_id": 772758995,
                "symbol": "DBMFE",
                "primary_exchange": "SBF",
            }
        ),
        lambda value: value["quote_spread_leg"]["daily_pairing"].update(
            field="midpoint"
        ),
        lambda value: value["quote_spread_leg"]["daily_pairing"].update(
            crossed_quote_repair_permitted=True
        ),
        lambda value: value["quote_spread_leg"]["daily_roster_aggregation"].update(
            all_panel_symbols_required=False
        ),
        lambda value: value["quote_spread_leg"]["monthly_aggregation"].update(
            minimum_valid_full_roster_days=10
        ),
        lambda value: value["financing_haircut_leg"]["fixed_collateral_classes"].pop(),
        lambda value: value["financing_haircut_leg"]["fixed_collateral_classes"][
            0
        ].update(exact_workbook_label="Corporate Securities"),
        lambda value: value["financing_haircut_leg"]["continuity_contract"].update(
            carried_value_counts_as_observation=True
        ),
        lambda value: value["financing_haircut_leg"]["release_availability"].update(
            actual_publication_timestamp_required=False
        ),
        lambda value: value["financing_haircut_leg"]["method_breaks"][
            "may_2024"
        ].update(standardization_window_reset=True),
        lambda value: value["financing_haircut_leg"]["method_breaks"][
            "november_2025"
        ].update(standardization_window_reset=False),
        lambda value: value["standardization"].update(window="expanding"),
        lambda value: value["standardization"].update(current_month_in_window=0),
        lambda value: value["scope"].update(unit="standard_score_change"),
        lambda value: value["preregistration"].update(
            status="method_proposal_complete_sources_and_pit_blocked"
        ),
        lambda value: value["composite_and_factor"].update(
            one_leg_fallback_permitted=True
        ),
        lambda value: value["financing_haircut_leg"]["method_breaks"][
            "november_2025"
        ].update(current_post_break_factor_output_permitted=True),
        lambda value: value["authority"].update(factor_admission_authorized=True),
        lambda value: value["unavailable_data_archives"].pop(),
        lambda value: value["blockers"].pop(),
    ],
)
def test_contract_semantics_types_missingness_breaks_and_authority_are_immutable(
    proposal, mutation
):
    mutation(proposal)
    with pytest.raises(ValueError):
        validate_market_liquidity_proposal(proposal, verify_repository_artifacts=False)


@pytest.mark.parametrize(
    "field",
    [
        "scenario_outcomes",
        "empirical_outcomes",
        "calibration_estimates",
        "factor_outcomes",
        "prepared_factor_values",
        "trade_recommendations",
    ],
)
def test_results_or_trade_content_cannot_be_smuggled_at_any_depth(proposal, field):
    proposal["source_audit"]["new_york_fed"][field] = []
    with pytest.raises(ValueError, match="empirical result field"):
        validate_market_liquidity_proposal(proposal, verify_repository_artifacts=False)


def test_nonfinite_number_cannot_enter_canonical_contract(proposal):
    proposal["source_audit"]["new_york_fed"]["unexpected"] = float("nan")
    with pytest.raises(ValueError, match="Out of range float values"):
        validate_market_liquidity_proposal(proposal, verify_repository_artifacts=False)


def test_proposal_withholds_retrieval_results_database_admission_and_authority(
    proposal,
):
    preregistration = proposal["preregistration"]
    assert preregistration == {
        "status": EXPECTED_STATUS,
        "empirical_outcomes_inspected": False,
        "empirical_results_present": False,
        "scenario_results_accessed": False,
        "provider_data_retrieved": False,
        "database_mutated": False,
        "admission_claimed": False,
        "mutation_policy": "new_version_required",
    }
    assert proposal["authority"] == AUTHORITY
    assert all(value is False for value in AUTHORITY.values())
    assert proposal["unavailable_data_archives"] == UNAVAILABLE_DATA_ARCHIVES
    assert proposal["blockers"] == BLOCKERS


def test_no_source_or_pit_blocker_is_claimed_closed(proposal):
    assert proposal["preregistration"]["status"] == EXPECTED_STATUS
    assert (
        proposal["source_audit"]["new_york_fed"]["provider_extraction_performed"]
        is False
    )
    assert (
        proposal["source_audit"]["ibkr"]["historical_as_known_capture_established"]
        is False
    )
    assert "method_not_integrated_into_a_new_stage3_preregistration_version" in BLOCKERS
    assert "independent_review_and_owner_acceptance_absent" in BLOCKERS


def _quote_bar(
    *,
    series: str,
    close: object,
    instrument_id: str = ANCHOR_INSTRUMENT_IDS[0],
    observation_date: str = "2026-01-15",
) -> dict:
    return {
        "instrument_id": instrument_id,
        "observation_date": observation_date,
        "series": series,
        "close": close,
        "bar_size": "1 day",
        "use_rth": True,
        "timezone": "Europe/Amsterdam",
        "session_label": "primary_session",
    }


def _months_before(current_month: str, count: int = 120) -> list[str]:
    year, month = (int(part) for part in current_month.split("-"))
    current_index = year * 12 + month - 1
    return [
        f"{index // 12:04d}-{index % 12 + 1:02d}"
        for index in range(current_index - count, current_index)
    ]


def _prior_observations(current_month: str, levels: list[float]) -> list[dict]:
    months = _months_before(current_month, len(levels))
    return [
        {"month": month, "level": level}
        for month, level in zip(months, levels, strict=True)
    ]


def test_paired_proportional_quote_spread_uses_exact_midpoint_formula():
    result = paired_proportional_quote_spread(
        _quote_bar(series="BID", close=99.0),
        _quote_bar(series="ASK", close=101.0),
    )

    assert result == pytest.approx(0.02)
    assert math.isfinite(result)


@pytest.mark.parametrize(
    ("bid_close", "ask_close"),
    [
        (0.0, 101.0),
        (-1.0, 101.0),
        (99.0, 0.0),
        (99.0, -1.0),
        (float("nan"), 101.0),
        (99.0, float("inf")),
        (101.0, 100.0),
        (100.0, 100.0),
        (True, 101.0),
    ],
)
def test_paired_quote_abstains_on_nonfinite_nonpositive_crossed_or_locked_values(
    bid_close, ask_close
):
    assert (
        paired_proportional_quote_spread(
            _quote_bar(series="BID", close=bid_close),
            _quote_bar(series="ASK", close=ask_close),
        )
        is None
    )


def test_paired_quote_abstains_when_pair_metadata_differs():
    ask = _quote_bar(series="ASK", close=101.0)
    ask["session_label"] = "different_session"

    assert (
        paired_proportional_quote_spread(_quote_bar(series="BID", close=99.0), ask)
        is None
    )


@pytest.mark.parametrize(
    "mutation", ["missing", "extra", "wrong_side", "unknown_anchor"]
)
def test_paired_quote_rejects_non_exact_schema_or_identity(mutation):
    bid = _quote_bar(series="BID", close=99.0)
    ask = _quote_bar(series="ASK", close=101.0)
    if mutation == "missing":
        bid.pop("bar_size")
    elif mutation == "extra":
        bid["unexpected"] = "value"
    elif mutation == "wrong_side":
        bid["series"] = "ASK"
    else:
        bid["instrument_id"] = ask["instrument_id"] = "not-an-anchor"

    with pytest.raises(ValueError):
        paired_proportional_quote_spread(bid, ask)


def _daily_panel_records(date_value: str = "2026-01-15") -> list[dict]:
    return [
        {
            "instrument_id": instrument_id,
            "observation_date": date_value,
            "proportional_spread": (index + 1) / 100.0,
        }
        for index, instrument_id in enumerate(ANCHOR_INSTRUMENT_IDS)
    ]


def test_fixed_six_panel_daily_median_requires_and_uses_all_six_anchors():
    result = fixed_six_panel_daily_median(_daily_panel_records())

    assert result == pytest.approx(0.035)
    assert math.isfinite(result)


@pytest.mark.parametrize(
    "mutation", ["missing", "duplicate", "mixed_date", "invalid_value"]
)
def test_fixed_six_panel_abstains_without_one_symbol_fallback(mutation):
    records = _daily_panel_records()
    if mutation == "missing":
        records.pop()
    elif mutation == "duplicate":
        records[-1]["instrument_id"] = records[0]["instrument_id"]
    elif mutation == "mixed_date":
        records[-1]["observation_date"] = "2026-01-16"
    else:
        records[-1]["proportional_spread"] = float("nan")

    assert fixed_six_panel_daily_median(records) is None


def test_fixed_six_panel_rejects_non_exact_record_schema():
    records = _daily_panel_records()
    records[0]["unexpected"] = True

    with pytest.raises(ValueError, match="schema is not exact"):
        fixed_six_panel_daily_median(records)


def test_fixed_six_panel_rejects_impossible_proportional_spread_domain():
    records = _daily_panel_records()
    for record in records:
        record["proportional_spread"] = 2.0
    assert fixed_six_panel_daily_median(records) is None


def _expected_dates(count: int) -> list[str]:
    return [f"2026-01-{day:02d}" for day in range(1, count + 1)]


def _monthly_records(dates: list[str]) -> list[dict]:
    return [
        {"observation_date": value, "full_panel_spread": index / 1000.0 + 0.001}
        for index, value in enumerate(dates)
    ]


def test_monthly_median_passes_at_fifteen_days_and_at_least_four_fifths_coverage():
    expected = _expected_dates(18)
    records = _monthly_records(expected[:15])

    result = monthly_full_panel_median(records, expected)

    assert result == pytest.approx(
        statistics.median(item["full_panel_spread"] for item in records)
    )
    assert math.isfinite(result)


def test_monthly_median_abstains_below_fifteen_valid_days():
    expected = _expected_dates(17)
    assert monthly_full_panel_median(_monthly_records(expected[:14]), expected) is None


def test_monthly_median_abstains_below_exact_four_fifths_coverage():
    expected = _expected_dates(19)
    assert monthly_full_panel_median(_monthly_records(expected[:15]), expected) is None


def test_monthly_median_rejects_impossible_proportional_spread_domain():
    expected = _expected_dates(18)
    records = _monthly_records(expected[:15])
    records[-1]["full_panel_spread"] = 2.0
    assert monthly_full_panel_median(records, expected) is None


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate_daily",
        "duplicate_expected",
        "unexpected_day",
        "mixed_month",
        "nonfinite",
    ],
)
def test_monthly_median_rejects_nonunique_or_invalid_date_panel(mutation):
    expected = _expected_dates(18)
    records = _monthly_records(expected[:15])
    if mutation == "duplicate_daily":
        records[-1]["observation_date"] = records[0]["observation_date"]
    elif mutation == "duplicate_expected":
        expected[-1] = expected[0]
    elif mutation == "unexpected_day":
        records[-1]["observation_date"] = "2026-01-31"
    elif mutation == "mixed_month":
        expected[-1] = "2026-02-01"
    else:
        records[-1]["full_panel_spread"] = float("inf")

    assert monthly_full_panel_median(records, expected) is None


def test_three_class_haircut_uses_exact_labels_and_equal_thirds():
    result = fixed_three_class_haircut_level(
        {
            "Corporates Investment Grade": 0.02,
            "Corporates Non Investment Grade": 0.10,
            "Equities": 0.06,
        }
    )

    assert result == pytest.approx(0.06)
    assert math.isfinite(result)


@pytest.mark.parametrize("bad_value", [None, -0.01, float("nan"), float("inf"), True])
def test_three_class_haircut_abstains_on_missing_negative_or_nonfinite_value(bad_value):
    values = {
        "Corporates Investment Grade": 0.02,
        "Corporates Non Investment Grade": 0.10,
        "Equities": 0.06,
    }
    values["Equities"] = bad_value

    assert fixed_three_class_haircut_level(values) is None


@pytest.mark.parametrize("mutation", ["missing", "extra", "combined_label"])
def test_three_class_haircut_rejects_any_non_exact_label_set(mutation):
    values = {
        "Corporates Investment Grade": 0.02,
        "Corporates Non Investment Grade": 0.10,
        "Equities": 0.06,
    }
    if mutation == "missing":
        values.pop("Equities")
    elif mutation == "extra":
        values["Other"] = 0.20
    else:
        values["Corporate Securities"] = values.pop("Corporates Investment Grade")

    with pytest.raises(ValueError, match="schema is not exact"):
        fixed_three_class_haircut_level(values)


def test_regime_guard_accepts_exact_prebreak_prior_window():
    assert same_regime_prior_window_permitted(
        "2025-10", _months_before("2025-10"), leg_id="financing_haircut_leg"
    )


def test_regime_guard_rejects_cross_break_current_postbreak_window():
    assert not same_regime_prior_window_permitted(
        "2026-08", _months_before("2026-08"), leg_id="financing_haircut_leg"
    )


def test_regime_guard_makes_postbreak_unavailable_before_120_prior_months():
    assert not same_regime_prior_window_permitted(
        "2030-11",
        _months_before("2030-11", 60),
        leg_id="financing_haircut_leg",
    )


def test_regime_guard_accepts_first_full_postbreak_prior_window():
    assert same_regime_prior_window_permitted(
        "2035-11", _months_before("2035-11"), leg_id="financing_haircut_leg"
    )


def test_quote_leg_does_not_inherit_the_haircut_method_break():
    assert same_regime_prior_window_permitted(
        "2026-11", _months_before("2026-11"), leg_id="quote_spread_leg"
    )


def test_regime_guard_rejects_unknown_leg_id():
    with pytest.raises(ValueError, match="leg id is not exact"):
        same_regime_prior_window_permitted(
            "2025-10", _months_before("2025-10"), leg_id="unknown"
        )


@pytest.mark.parametrize("mutation", ["duplicate", "gap", "reversed"])
def test_regime_guard_rejects_nonunique_or_nonconsecutive_months(mutation):
    months = _months_before("2025-10")
    if mutation == "duplicate":
        months[-1] = months[-2]
    elif mutation == "gap":
        months.pop(60)
        months.insert(60, "2000-01")
    else:
        months.reverse()

    assert not same_regime_prior_window_permitted(
        "2025-10", months, leg_id="financing_haircut_leg"
    )


def test_prior_month_sample_zscore_uses_sample_standard_deviation():
    levels = [float(value) for value in range(1, 121)]
    result = prior_month_sample_zscore(
        "2025-10",
        121.0,
        _prior_observations("2025-10", levels),
        leg_id="financing_haircut_leg",
    )

    expected = (121.0 - statistics.mean(levels)) / statistics.stdev(levels)
    assert result == pytest.approx(expected)
    assert math.isfinite(result)


def test_prior_month_sample_zscore_abstains_on_zero_sample_sd():
    levels = [1.0] * 120
    assert (
        prior_month_sample_zscore(
            "2025-10",
            1.0,
            _prior_observations("2025-10", levels),
            leg_id="financing_haircut_leg",
        )
        is None
    )


@pytest.mark.parametrize(
    "mutation", ["short", "nonfinite", "cross_regime", "duplicate_month"]
)
def test_prior_month_sample_zscore_abstains_on_invalid_window(mutation):
    levels = [float(value) for value in range(1, 121)]
    current_month = "2025-10"
    observations = _prior_observations(current_month, levels)
    if mutation == "short":
        observations.pop()
    elif mutation == "nonfinite":
        observations[-1]["level"] = float("nan")
    elif mutation == "cross_regime":
        current_month = "2026-08"
        observations = _prior_observations(current_month, levels)
    else:
        observations[-1]["month"] = observations[-2]["month"]

    assert prior_month_sample_zscore(
        current_month,
        121.0,
        observations,
        leg_id="financing_haircut_leg",
    ) is None


def test_equal_two_leg_composite_and_level_change_are_finite():
    current = equal_two_leg_composite(1.25, -0.25)
    prior = equal_two_leg_composite(0.75, -0.25)
    change = composite_level_change(current, prior)

    assert current == pytest.approx(0.5)
    assert prior == pytest.approx(0.25)
    assert change == pytest.approx(0.25)
    assert all(math.isfinite(value) for value in (current, prior, change))


@pytest.mark.parametrize(
    ("quote", "haircut"),
    [(None, 1.0), (1.0, None), (float("nan"), 1.0), (1.0, float("inf"))],
)
def test_equal_two_leg_composite_never_uses_one_leg_fallback(quote, haircut):
    assert equal_two_leg_composite(quote, haircut) is None


@pytest.mark.parametrize(
    ("current", "prior"),
    [(None, 1.0), (1.0, None), (float("nan"), 1.0), (1.0, float("inf"))],
)
def test_composite_level_change_abstains_on_any_nonfinite_level(current, prior):
    assert composite_level_change(current, prior) is None


def test_extreme_finite_inputs_never_emit_nonfinite_outputs():
    assert (
        paired_proportional_quote_spread(
            _quote_bar(series="BID", close=8e307),
            _quote_bar(series="ASK", close=1e308),
        )
        is None
    )
    assert (
        fixed_three_class_haircut_level(
            {
                label: 1e308
                for label in (
                    "Corporates Investment Grade",
                    "Corporates Non Investment Grade",
                    "Equities",
                )
            }
        )
        is None
    )
    assert equal_two_leg_composite(1e308, 1e308) is None
    assert composite_level_change(1e308, -1e308) is None
