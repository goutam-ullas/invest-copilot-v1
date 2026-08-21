from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_layer1_bis_panel as bis_panel


pytestmark = pytest.mark.unit


def _spec():
    return copy.deepcopy(bis_panel.load_bis_selected_series_spec())


def _receipt():
    return copy.deepcopy(bis_panel.load_bis_selected_panel_receipt())


def test_bis_selected_series_spec_is_valid_research_only_source_plan():
    spec = _spec()

    assert bis_panel.validate_bis_selected_series_spec(spec) == ()
    assert spec["source_id"] == bis_panel.SOURCE_ID
    assert spec["data_vintage_classification"] == bis_panel.VINTAGE_CLASS
    assert spec["authority"] == bis_panel.AUTHORITY
    assert len(spec["selected_series"]) == 8
    assert {item["frequency"] for item in spec["selected_series"]} == {"M", "Q"}
    assert {item["data_family"] for item in spec["selected_series"]} == {
        "credit_and_leverage",
        "external_balance",
        "real_assets",
    }


def test_bis_selected_panel_receipt_validates_current_vintage_panel():
    receipt = _receipt()
    summary = bis_panel.summarize_bis_selected_panel_receipt(receipt)

    assert bis_panel.validate_bis_selected_panel_receipt(receipt) == ()
    assert summary["valid"] is True
    assert summary["source_id"] == bis_panel.SOURCE_ID
    assert summary["data_vintage_classification"] == bis_panel.VINTAGE_CLASS
    assert summary["selected_series_count"] == 8
    assert summary["distinct_reference_area_count"] == 66
    assert summary["row_count"] == 97288
    assert summary["non_null_value_count"] == 88888
    assert summary["frequency_counts"] == {"M": 48384, "Q": 48904}
    assert summary["capital_authority_present"] is False
    assert receipt["authority"] == bis_panel.AUTHORITY


def test_bis_selected_panel_rejects_forecast_or_capital_authority():
    receipt = _receipt()
    receipt["authority"]["forecast_skill_claim"] = True
    receipt["authority"]["trades"] = True

    issues = bis_panel.validate_bis_selected_panel_receipt(receipt)

    assert "bis_selected_panel_receipt_authority_widened_or_changed" in issues
    assert "bis_selected_panel_receipt_forecast_skill_claim_must_be_false" in issues
    assert "bis_selected_panel_receipt_trades_must_be_false" in issues


def test_bis_selected_panel_rejects_point_in_time_relabeling():
    receipt = _receipt()
    receipt["data_vintage_classification"] = "point_in_time"

    issues = bis_panel.validate_bis_selected_panel_receipt(receipt)

    assert "bis_selected_panel_receipt_vintage_classification_differs" in issues


def test_bis_selected_panel_requires_summary_row_totals():
    receipt = _receipt()
    receipt["selected_series_summaries"][0]["rows"] += 1

    issues = bis_panel.validate_bis_selected_panel_receipt(receipt)

    assert "bis_selected_series_summary_0_grid_count_differs" in issues
    assert "bis_normalized_panel_row_count_differs_from_summaries" in issues


def test_bis_selected_panel_summary_set_must_match_spec():
    receipt = _receipt()
    removed = receipt["selected_series_summaries"].pop()

    issues = bis_panel.validate_bis_selected_panel_receipt(receipt)

    expected = f"bis_selected_panel_receipt_summary_set_differs:{removed['selected_series_id']}:"
    assert expected in issues


def test_bis_selected_series_spec_rejects_unknown_family_and_duplicate():
    spec = _spec()
    spec["selected_series"][1]["selected_series_id"] = spec["selected_series"][0][
        "selected_series_id"
    ]
    spec["selected_series"][2]["data_family"] = "not_a_family"

    issues = bis_panel.validate_bis_selected_series_spec(spec)

    assert "duplicate_bis_selected_series_id:bis_credit_to_gdp_private" in issues
    assert "bis_selected_series_2_unknown_data_family" in issues
