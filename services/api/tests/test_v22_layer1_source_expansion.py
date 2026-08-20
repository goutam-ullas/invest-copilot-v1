from __future__ import annotations

import copy

import pytest

from app.fund_policy import v22_layer1_source_expansion as source_expansion


pytestmark = pytest.mark.unit


def _payload():
    return copy.deepcopy(source_expansion.load_source_expansion_register())


def test_source_expansion_register_is_valid():
    payload = _payload()
    summary = source_expansion.summarize_source_expansion_register()

    assert source_expansion.validate_source_expansion_register(payload) == ()
    assert summary["status"] == source_expansion.STATUS
    assert summary["gap_count"] == 7
    assert summary["owner_decision_required_count"] == 4
    assert summary["broker_or_account_required_count"] == 1
    assert summary["capital_authority_present"] is False
    assert summary["status_counts"] == {
        "BROKER_READ_ONLY_AND_RETURN_SOURCE_BINDING_REQUIRED": 1,
        "ISSUER_OR_VENDOR_FIELD_ACCESS_REQUIRED": 1,
        "OWNER_DATA_BUDGET_DECISION_REQUIRED": 1,
        "PUBLIC_ACQUISITION_NEXT_REQUIRES_SEPARATE_RECEIPT": 2,
        "SOURCE_REVIEW_REQUIRED_BEFORE_ACQUISITION": 2,
    }


def test_required_gap_ids_are_present_and_prioritized():
    payload = _payload()
    gap_ids = {gap["gap_id"] for gap in payload["source_gap_register"]}
    ranks = [gap["priority_rank"] for gap in payload["source_gap_register"]]

    assert gap_ids == source_expansion.REQUIRED_GAP_IDS
    assert ranks == list(range(1, 8))


def test_input_references_are_hash_bound():
    payload = _payload()

    assert set(payload["input_references"]) == source_expansion.REQUIRED_INPUT_REFERENCES

    payload["input_references"]["candidate_slate_v1"]["sha256"] = "0" * 64

    issues = source_expansion.validate_source_expansion_register(payload)

    assert "input_reference_candidate_slate_v1_sha256_mismatch" in issues


def test_authority_cannot_be_widened_to_acquisition_or_capital():
    payload = _payload()
    payload["authority"]["network_acquisition_authorized"] = True
    payload["authority"]["orders"] = True

    issues = source_expansion.validate_source_expansion_register(payload)

    assert "authority_widened_or_changed" in issues
    assert "capital_or_external_authority_present" in issues


def test_owner_decision_queue_must_cover_owner_required_gaps():
    payload = _payload()
    payload["owner_decision_queue"] = [
        item
        for item in payload["owner_decision_queue"]
        if item["gap_id"] != "l1d7_country_market_returns_valuation"
    ]

    issues = source_expansion.validate_source_expansion_register(payload)

    assert (
        "owner_decision_queue_missing_gap_ids:"
        "l1d7_country_market_returns_valuation"
    ) in issues


def test_gap_source_candidates_require_https_and_access_class():
    payload = _payload()
    candidate = payload["source_gap_register"][0]["source_candidates"][0]
    candidate["source_url"] = "http://example.test"
    candidate["access_class"] = "unknown"

    issues = source_expansion.validate_source_expansion_register(payload)

    assert "source_gap_0_source_candidate_0_source_url_must_be_https" in issues
    assert "source_gap_0_source_candidate_0_invalid_access_class" in issues


def test_aggregate_counts_are_recomputed_by_validator():
    payload = _payload()
    payload["aggregate_results"]["gap_count"] = 99
    payload["aggregate_results"]["capital_authority_present"] = True

    issues = source_expansion.validate_source_expansion_register(payload)

    assert "aggregate_results_gap_count_differs" in issues
    assert "aggregate_results_capital_authority_present_differs" in issues
