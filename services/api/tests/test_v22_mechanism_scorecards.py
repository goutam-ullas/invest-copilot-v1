from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_mechanism_scorecards as scorecards


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(scorecards.load_mechanism_scorecards())


def test_layer1_mechanism_scorecards_are_valid_coverage_readiness_artifact():
    payload = _payload()
    summary = scorecards.summarize_mechanism_scorecards(payload)

    assert scorecards.validate_mechanism_scorecards(payload) == ()
    assert summary["valid"] is True
    assert summary["mechanism_count"] == 6
    assert summary["capital_authority_present"] is False
    assert summary["all_mechanisms_remain_seed_prior"] is True
    assert summary["grade_counts"] == {"SEED_PRIOR": 6}
    assert summary["readiness_counts"] == {
        "READY_FOR_FIRST_CURRENT_VINTAGE_MECHANISM_TEST": 6
    }
    assert payload["authority"] == scorecards.SCORECARD_AUTHORITY
    assert payload["policy"] == scorecards.SCORECARD_POLICY


def test_installed_global_panels_are_reflected_in_scorecards():
    payload = _payload()
    panels = {panel["source_id"]: panel for panel in payload["panel_summaries"]}

    assert set(panels) == {"world_bank_wdi", "imf_weo_sdmx", "bis_data_portal"}
    assert panels["world_bank_wdi"]["row_count"] == 257796
    assert panels["world_bank_wdi"]["non_null_value_count"] == 141671
    assert panels["imf_weo_sdmx"]["row_count"] == 117806
    assert panels["imf_weo_sdmx"]["non_null_value_count"] == 86816
    assert panels["bis_data_portal"]["row_count"] == 97288
    assert panels["bis_data_portal"]["non_null_value_count"] == 88888


def test_family_inventory_keeps_point_in_time_gap_visible():
    payload = _payload()

    for family in payload["family_inventory"]:
        assert family["covered_by_admitted_source"] is True
        assert family["point_in_time_ready"] is False

    rates = {
        family["family_id"]: family for family in payload["family_inventory"]
    }["rates"]
    assert "IMF IFS/DataMapper" in rates["known_gap"]


def test_scorecards_cannot_claim_mechanism_effect_or_capital_authority():
    payload = _payload()
    payload["authority"]["mechanism_effect_claim"] = True
    payload["authority"]["orders"] = True
    payload["scorecards"][0]["mechanism_grade"] = "MEASURED_PRIOR_HIGH"
    payload["scorecards"][1]["capital_authority"] = True
    payload["scorecards"][2]["scores"]["point_in_time_readiness_0_to_5"] = 3

    issues = scorecards.validate_mechanism_scorecards(payload)

    assert "scorecards_authority_widened_or_changed" in issues
    assert "scorecards_mechanism_effect_claim_must_be_false" in issues
    assert "scorecards_orders_must_be_false" in issues
    assert "scorecard_0_mechanism_grade_must_remain_seed_prior" in issues
    assert "scorecard_1_capital_authority_must_be_false" in issues
    assert "scorecard_2_point_in_time_score_must_be_zero" in issues


def test_scorecard_family_arithmetic_fails_closed():
    payload = _payload()
    payload["scorecards"][0]["missing_data_families"].append("macro_growth")

    issues = scorecards.validate_mechanism_scorecards(payload)

    assert (
        "scorecard_0_missing_data_families_must_equal_required_minus_covered" in issues
    )


def test_input_reference_hashes_bind_scorecards_to_source_artifacts():
    payload = _payload()
    payload["input_references"]["data_bed_manifest"]["sha256"] = "0" * 64

    issues = scorecards.validate_mechanism_scorecards(payload)

    assert "input_reference_data_bed_manifest_hash_differs" in issues
