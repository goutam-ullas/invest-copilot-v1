from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_layer1_integrated_quality_regime_map as regime_map


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(regime_map.load_integrated_quality_regime_map())


def test_integrated_quality_regime_map_is_valid():
    payload = _payload()
    summary = regime_map.summarize_integrated_quality_regime_map()

    assert regime_map.validate_integrated_quality_regime_map(payload) == ()
    assert summary["status"] == regime_map.STATUS
    assert summary["source_count"] == 3
    assert summary["country_count"] >= 217
    assert summary["measured_regime_count"] == 10
    assert summary["unresolved_regime_count"] == 2
    assert summary["capital_authority_present"] is False
    assert summary["quality_tier_counts"]["high"] > 100
    assert summary["quality_tier_counts"]["medium"] > 40


def test_every_seed_regime_label_is_classified():
    payload = _payload()
    labels = {item["regime_label"] for item in payload["regime_label_results"]}
    unresolved = {
        item["regime_label"]
        for item in payload["regime_label_results"]
        if item["support_status"] == "UNRESOLVED_UNSUPPORTED_IN_INSTALLED_PANEL"
    }

    assert labels == regime_map.REGIME_LABELS
    assert unresolved == {"war_or_disaster", "commodity_scarcity_shock"}


def test_input_references_are_hash_bound():
    payload = _payload()

    assert set(payload["input_references"]) >= regime_map.REQUIRED_INPUT_REFERENCES
    assert regime_map.validate_integrated_quality_regime_map(payload) == ()

    first_key = next(iter(payload["input_references"]))
    payload["input_references"][first_key]["sha256"] = "0" * 64

    issues = regime_map.validate_integrated_quality_regime_map(payload)

    assert f"input_reference_{first_key}_sha256_mismatch" in issues


def test_integrated_panel_is_hash_bound_and_complete_enough():
    payload = _payload()
    panel = payload["integrated_country_year_panel"]

    assert panel["row_count"] >= 14322
    assert panel["country_count"] >= 217
    assert panel["minimum_year"] == 1960
    assert panel["maximum_year"] == 2025
    assert set(panel["label_columns"]) == regime_map.REGIME_LABELS


def test_public_family_coverage_is_present():
    payload = _payload()
    families = {item["data_family"] for item in payload["family_coverage"]}

    assert families >= regime_map.REQUIRED_PUBLIC_FAMILIES


def test_authority_and_policy_cannot_be_widened():
    payload = _payload()
    payload["authority"]["allocation"] = True

    issues = regime_map.validate_integrated_quality_regime_map(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_authority_present" in issues

    payload = _payload()
    payload["policy"]["regime_labels_are_descriptive_not_forecast_skill"] = False

    issues = regime_map.validate_integrated_quality_regime_map(payload)

    assert "policy_widened_or_changed" in issues
