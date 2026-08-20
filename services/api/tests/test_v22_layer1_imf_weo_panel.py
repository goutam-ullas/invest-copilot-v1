from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_layer1_imf_weo_panel as imf_weo


pytestmark = pytest.mark.unit


def _spec():
    return copy.deepcopy(imf_weo.load_imf_weo_indicator_spec())


def _receipt():
    return copy.deepcopy(imf_weo.load_imf_weo_panel_receipt())


def test_imf_weo_indicator_spec_is_valid_research_only_source_plan():
    spec = _spec()

    assert imf_weo.validate_imf_weo_indicator_spec(spec) == ()
    assert spec["source_id"] == imf_weo.SOURCE_ID
    assert spec["dataflow_id"] == imf_weo.DATAFLOW_ID
    assert spec["data_vintage_classification"] == imf_weo.VINTAGE_CLASS
    assert spec["authority"] == imf_weo.AUTHORITY
    assert len(spec["indicators"]) == 13
    assert {item["data_family"] for item in spec["indicators"]} == {
        "demographics_productivity",
        "external_balance",
        "fiscal",
        "inflation",
        "macro_growth",
    }


def test_imf_weo_public_receipt_validates_current_vintage_panel():
    receipt = _receipt()
    summary = imf_weo.summarize_imf_weo_panel_receipt(receipt)

    assert imf_weo.validate_imf_weo_panel_receipt(receipt) == ()
    assert summary["valid"] is True
    assert summary["source_id"] == imf_weo.SOURCE_ID
    assert summary["data_vintage_classification"] == imf_weo.VINTAGE_CLASS
    assert summary["indicator_count"] == 13
    assert summary["country_count"] == 197
    assert summary["year_count"] == 46
    assert summary["row_count"] == 117806
    assert summary["non_null_value_count"] == 86816
    assert summary["capital_authority_present"] is False
    assert receipt["authority"] == imf_weo.AUTHORITY


def test_imf_weo_receipt_rejects_forecast_or_capital_authority():
    receipt = _receipt()
    receipt["authority"]["forecast_skill_claim"] = True
    receipt["authority"]["allocation"] = True

    issues = imf_weo.validate_imf_weo_panel_receipt(receipt)

    assert "imf_weo_receipt_authority_widened_or_changed" in issues
    assert "imf_weo_receipt_forecast_skill_claim_must_be_false" in issues
    assert "imf_weo_receipt_allocation_must_be_false" in issues


def test_imf_weo_receipt_rejects_point_in_time_relabeling():
    receipt = _receipt()
    receipt["data_vintage_classification"] = "point_in_time"

    issues = imf_weo.validate_imf_weo_panel_receipt(receipt)

    assert "imf_weo_receipt_vintage_classification_differs" in issues


def test_imf_weo_receipt_requires_full_grid_counts():
    receipt = _receipt()
    receipt["normalized_panel"]["row_count"] += 1

    issues = imf_weo.validate_imf_weo_panel_receipt(receipt)

    assert "imf_weo_normalized_panel_full_grid_count_differs" in issues


def test_imf_weo_receipt_indicator_set_must_match_spec():
    receipt = _receipt()
    removed = receipt["indicator_summaries"].pop()

    issues = imf_weo.validate_imf_weo_panel_receipt(receipt)

    expected = f"imf_weo_receipt_indicator_summary_set_differs:{removed['indicator_id']}:"
    assert expected in issues


def test_imf_weo_indicator_spec_rejects_unknown_family_and_duplicate():
    spec = _spec()
    spec["indicators"][1]["indicator_id"] = spec["indicators"][0]["indicator_id"]
    spec["indicators"][2]["data_family"] = "not_a_family"

    issues = imf_weo.validate_imf_weo_indicator_spec(spec)

    assert "duplicate_imf_weo_indicator_id:NGDP_RPCH" in issues
    assert "imf_weo_indicator_spec_2_unknown_data_family" in issues
