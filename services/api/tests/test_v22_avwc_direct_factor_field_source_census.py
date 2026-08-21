from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_avwc_direct_factor_field_source_census as census


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(census.load_avwc_direct_factor_field_source_census())


def test_avwc_direct_factor_field_source_census_is_valid_and_blocks_pilot():
    payload = _payload()
    summary = census.summarize_avwc_direct_factor_field_source_census()

    assert census.validate_avwc_direct_factor_field_source_census(payload) == ()
    assert payload["authority"] == census.AUTHORITY
    assert summary["status"] == census.STATUS
    assert summary["direct_identity_weight_available"] is True
    assert summary["direct_avwc_country_available"] is False
    assert summary["direct_avwc_sector_available"] is False
    assert summary["direct_security_valuation_available"] is False
    assert summary["direct_security_profitability_available"] is False
    assert summary["ready_for_learning_pilot_review"] is False
    assert summary["capital_authority_present"] is False


def test_source_documents_and_required_fields_are_complete():
    payload = _payload()
    document_ids = {item["source_id"] for item in payload["source_documents_reviewed"]}
    field_groups = {item["field_group"] for item in payload["required_field_census"]}

    assert document_ids == census.REQUIRED_SOURCE_DOCUMENTS
    assert field_groups == census.REQUIRED_FIELD_GROUPS
    assert payload["quality_controls"]["holdings_feed_null_country_sector_recorded"] is True
    assert any(
        item["source_id"] == "avwc_official_total_holdings"
        and item["direct_security_level_country_sector_fields_found"] is False
        and "sector_explicit_null" in item["observed_fields"]
        for item in payload["source_documents_reviewed"]
    )


def test_portfolio_level_characteristics_are_not_security_level_fields():
    payload = _payload()

    assert len(payload["portfolio_level_characteristics"]) >= 3
    assert {
        "wtd_avg_market_cap",
        "weighted_average_book_market",
        "weighted_average_profits_book",
    } <= {item["metric"] for item in payload["portfolio_level_characteristics"]}
    for item in payload["portfolio_level_characteristics"]:
        assert "security-level" in item["not_admitted_as"]


def test_input_and_source_hashes_are_enforced():
    payload = _payload()
    payload["input_references"]["source_expansion_register_v1"]["sha256"] = "0" * 64
    payload["source_documents_reviewed"][0]["source_hash"] = "0" * 64

    issues = census.validate_avwc_direct_factor_field_source_census(payload)

    assert "input_reference_source_expansion_register_v1_sha256_mismatch" in issues
    assert any(issue.endswith("_source_hash_mismatch") for issue in issues)


def test_widened_authority_and_fake_readiness_are_rejected():
    payload = _payload()
    payload["authority"]["vendor_purchase_authorized"] = True
    payload["authority"]["orders"] = True
    payload["aggregate_results"]["direct_security_valuation_available"] = True
    payload["aggregate_results"]["ready_for_learning_pilot_review"] = True
    payload["aggregate_results"]["capital_authority_present"] = True

    issues = census.validate_avwc_direct_factor_field_source_census(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "aggregate_results_direct_security_valuation_available_differs" in issues
    assert "aggregate_results_ready_for_learning_pilot_review_differs" in issues
    assert "aggregate_results_capital_authority_present_differs" in issues


def test_owner_decision_routes_must_be_known_and_https():
    payload = _payload()
    payload["source_candidate_routes"][0]["source_url"] = "http://example.test"
    payload["source_candidate_routes"][0]["access_class"] = "unknown"
    payload["owner_decision_queue"][0]["candidate_routes"].append("missing-route")

    issues = census.validate_avwc_direct_factor_field_source_census(payload)

    assert "source_route_0_source_url_must_be_https" in issues
    assert "source_route_0_access_class_invalid" in issues
    assert "owner_decision_0_candidate_routes_unknown" in issues
