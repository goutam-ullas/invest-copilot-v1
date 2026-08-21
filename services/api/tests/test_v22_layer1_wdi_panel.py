from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_layer1_wdi_panel as wdi_panel


pytestmark = pytest.mark.unit


def _spec():
    return copy.deepcopy(wdi_panel.load_wdi_indicator_spec())


def _receipt():
    return copy.deepcopy(wdi_panel.load_wdi_panel_receipt())


def test_wdi_indicator_spec_is_valid_research_only_source_plan():
    spec = _spec()

    assert wdi_panel.validate_wdi_indicator_spec(spec) == ()
    assert spec["source_id"] == wdi_panel.SOURCE_ID
    assert spec["data_vintage_classification"] == wdi_panel.VINTAGE_CLASS
    assert spec["authority"] == wdi_panel.AUTHORITY
    assert len(spec["indicators"]) == 18
    assert {item["data_family"] for item in spec["indicators"]} == {
        "credit_and_leverage",
        "demographics_productivity",
        "external_balance",
        "fiscal",
        "inflation",
        "liquidity_and_structure",
        "macro_growth",
        "rates",
    }


def test_wdi_public_receipt_validates_current_vintage_panel():
    receipt = _receipt()
    summary = wdi_panel.summarize_wdi_panel_receipt(receipt)

    assert wdi_panel.validate_wdi_panel_receipt(receipt) == ()
    assert summary["valid"] is True
    assert summary["source_id"] == wdi_panel.SOURCE_ID
    assert summary["data_vintage_classification"] == wdi_panel.VINTAGE_CLASS
    assert summary["indicator_count"] == 18
    assert summary["country_count"] == 217
    assert summary["year_count"] == 66
    assert summary["row_count"] == 257796
    assert summary["non_null_value_count"] == 141671
    assert summary["capital_authority_present"] is False
    assert receipt["authority"] == wdi_panel.AUTHORITY


def test_wdi_receipt_rejects_forecast_or_capital_authority():
    receipt = _receipt()
    receipt["authority"]["forecast_skill_claim"] = True
    receipt["authority"]["orders"] = True

    issues = wdi_panel.validate_wdi_panel_receipt(receipt)

    assert "wdi_receipt_authority_widened_or_changed" in issues
    assert "wdi_receipt_forecast_skill_claim_must_be_false" in issues
    assert "wdi_receipt_orders_must_be_false" in issues


def test_wdi_receipt_rejects_point_in_time_relabeling():
    receipt = _receipt()
    receipt["data_vintage_classification"] = "point_in_time"

    issues = wdi_panel.validate_wdi_panel_receipt(receipt)

    assert "wdi_receipt_vintage_classification_differs" in issues


def test_wdi_receipt_requires_full_grid_counts():
    receipt = _receipt()
    receipt["normalized_panel"]["row_count"] += 1

    issues = wdi_panel.validate_wdi_panel_receipt(receipt)

    assert "normalized_panel_full_grid_count_differs" in issues


def test_wdi_receipt_indicator_set_must_match_spec():
    receipt = _receipt()
    removed = receipt["indicator_summaries"].pop()

    issues = wdi_panel.validate_wdi_panel_receipt(receipt)

    assert f"wdi_receipt_indicator_summary_set_differs:{removed['indicator_id']}:" in issues


def test_wdi_indicator_spec_rejects_unknown_family_and_duplicate():
    spec = _spec()
    spec["indicators"][1]["indicator_id"] = spec["indicators"][0]["indicator_id"]
    spec["indicators"][2]["data_family"] = "not_a_family"

    issues = wdi_panel.validate_wdi_indicator_spec(spec)

    assert "duplicate_indicator_id:NY.GDP.MKTP.KD.ZG" in issues
    assert "indicator_spec_2_unknown_data_family" in issues
