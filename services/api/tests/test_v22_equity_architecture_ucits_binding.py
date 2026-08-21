from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_equity_architecture_ucits_binding as binding


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(binding.load_ucits_binding())


def test_ucits_binding_receipt_is_valid_and_blocks_return_test():
    payload = _payload()
    summary = binding.summarize_ucits_binding()

    assert binding.validate_ucits_binding(payload) == ()
    assert summary["status"] == binding.STATUS
    assert summary["selected_product_count"] == 4
    assert summary["contracts_resolved_count"] == 0
    assert summary["return_sources_hash_bound_count"] == 0
    assert summary["ready_for_return_test_count"] == 0
    assert summary["account_connection_authorized"] is False
    assert summary["capital_authority_present"] is False
    assert payload["authority"] == binding.AUTHORITY


def test_exact_ucits_products_and_weights_are_preserved():
    payload = _payload()
    by_sleeve = {
        record["sleeve_id"]: record for record in payload["product_binding_records"]
    }

    assert set(by_sleeve) == set(binding.FROZEN_WEIGHTS)
    for sleeve_id, expected in binding.EXPECTED_PRODUCTS.items():
        record = by_sleeve[sleeve_id]
        identity = record["product_identity"]
        assert record["frozen_weight_percent"] == binding.FROZEN_WEIGHTS[sleeve_id]
        assert identity["isin"] == expected["isin"]
        assert identity["ticker"] == expected["ticker"]
        assert identity["trading_currency"] == expected["trading_currency"]
        assert record["sleeve_binding_status"] == "BLOCKED_PENDING_IBKR_CONTRACT_AND_RETURN_SOURCE"


def test_ibkr_contract_requests_are_read_only_and_field_complete():
    payload = _payload()

    for record in payload["product_binding_records"]:
        request = record["ibkr_contract_request"]
        assert request["request_status"] == "PENDING_READ_ONLY_IBKR_RESPONSE"
        assert request["read_only_only"] is True
        assert request["sec_type"] == "STK"
        assert request["required_response_fields"] == binding.REQUIRED_IBKR_FIELDS
        assert any("order" in action for action in request["prohibited_actions"])


def test_return_sources_are_candidates_only_and_https():
    payload = _payload()

    for record in payload["product_binding_records"]:
        source_binding = record["return_source_binding"]
        assert (
            source_binding["binding_status"]
            == "CANDIDATE_SOURCES_IDENTIFIED_HISTORY_NOT_HASH_BOUND"
        )
        assert source_binding["required_history_fields"] == binding.REQUIRED_RETURN_HISTORY_FIELDS
        assert source_binding["candidate_sources"]
        for source in source_binding["candidate_sources"]:
            assert source["source_url"].startswith("https://")
            assert source["current_status"] == "candidate_only_history_not_downloaded_or_hash_bound"


def test_input_references_are_hash_bound():
    payload = _payload()
    payload["input_references"]["ucits_census_result_v1"]["sha256"] = "0" * 64

    issues = binding.validate_ucits_binding(payload)

    assert "input_reference_ucits_census_result_v1_sha256_mismatch" in issues


def test_widened_authority_and_fake_resolution_are_rejected():
    payload = _payload()
    payload["authority"]["orders"] = True
    payload["aggregate_results"]["contracts_resolved_count"] = 4
    payload["aggregate_results"]["ready_for_return_test_count"] = 4
    payload["aggregate_results"]["capital_authority_present"] = True

    issues = binding.validate_ucits_binding(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues
    assert "aggregate_results_contracts_resolved_count_differs" in issues
    assert "aggregate_results_ready_for_return_test_count_differs" in issues
    assert "aggregate_results_capital_authority_present_must_be_false" in issues


def test_bad_source_candidate_and_contract_request_are_rejected():
    payload = _payload()
    record = payload["product_binding_records"][0]
    record["ibkr_contract_request"]["read_only_only"] = False
    record["return_source_binding"]["candidate_sources"][0]["source_url"] = "http://example.test"
    record["return_source_binding"]["candidate_sources"][0]["access_class"] = "paid"

    issues = binding.validate_ucits_binding(payload)

    assert "us_large_cap_ibkr_request_must_be_read_only" in issues
    assert "us_large_cap_source_candidate_0_source_url_must_be_https" in issues
    assert "us_large_cap_source_candidate_0_invalid_access_class" in issues
