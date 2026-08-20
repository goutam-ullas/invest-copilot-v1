from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import v22_equity_architecture_ucits_census as census


pytestmark = pytest.mark.unit


def _payload():
    with census.DEFAULT_RECEIPT_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_tmp(tmp_path, payload):
    path = tmp_path / "ucits-census.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_ucits_census_is_valid_and_blocks_return_test():
    payload = _payload()
    summary = census.summarize_ucits_census()

    assert census.validate_ucits_census() == []
    assert payload["authority"] == census.AUTHORITY
    assert payload["candidate_architecture"]["frozen_weights_percent"] == census.FROZEN_WEIGHTS
    assert summary["selected_product_count"] == 4
    assert summary["return_test_status"] == "BLOCKED_BEFORE_RETURN_TEST"
    assert summary["capital_authority_present"] is False


def test_sleeve_map_preserves_exact_weights_and_exposure_gate():
    payload = _payload()
    by_sleeve = {item["sleeve_id"]: item for item in payload["product_census"]}

    assert set(by_sleeve) == set(census.FROZEN_WEIGHTS)
    assert by_sleeve["developed_ex_us"]["selected_product"]["isin"] == "IE0006WW1TQ4"
    assert by_sleeve["developed_ex_us"]["data_fitness"]["history_fitness"] == "SHORT_LIVE_HISTORY_BLOCKER"
    assert by_sleeve["us_small_cap"]["selected_product"]["isin"] == "IE00BJ38QD84"
    assert payload["rejected_near_misses"][0]["isin"] == "IE00B3VWM098"


def test_ucits_census_rejects_capital_authority_and_unblocked_returns(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["authority"]["allocation"] = True
    payload["aggregate_results"]["capital_authority_present"] = True
    payload["aggregate_results"]["return_test_status"] = "READY_FOR_RETURN_TEST"
    path = _write_tmp(tmp_path, payload)

    issues = census.validate_ucits_census(path)

    assert "authority must exactly match UCITS census authority" in issues
    assert "aggregate_results.capital_authority_present must be false" in issues
    assert "aggregate_results.return_test_status must be BLOCKED_BEFORE_RETURN_TEST" in issues


def test_ucits_census_enforces_source_hashes(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["product_census"][0]["selected_product"]["source_evidence"][0]["sha256"] = "0" * 64
    path = _write_tmp(tmp_path, payload)

    issues = census.validate_ucits_census(path)

    assert any("source sha256 mismatch" in issue for issue in issues)
