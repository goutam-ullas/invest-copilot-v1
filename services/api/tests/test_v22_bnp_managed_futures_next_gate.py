from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import v22_bnp_managed_futures_next_gate as bnp


pytestmark = pytest.mark.unit


def _payload():
    with bnp.DEFAULT_RECEIPT_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_tmp(tmp_path, payload):
    path = tmp_path / "bnp-next-gate.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_bnp_next_gate_is_valid_and_not_return_ready():
    payload = _payload()
    summary = bnp.summarize_bnp_next_gate()

    assert bnp.validate_bnp_next_gate() == []
    assert payload["authority"] == bnp.AUTHORITY
    assert summary["eligible_complete_sessions"] == 0
    assert summary["required_provisional_complete_sessions"] == 5
    assert summary["return_test_status"] == "BLOCKED_BEFORE_DIRECT_DATA_FITNESS"
    assert summary["pilot_readiness"] == "NOT_READY_FOR_PILOT"
    assert summary["capital_authority_present"] is False


def test_bnp_gate_keeps_document_methodology_and_account_blockers_open():
    payload = _payload()
    gate = payload["gate_status"]

    assert gate["documents"]["full_prospectus_status"] == "UNRESOLVED_NOTICE_ONLY"
    assert gate["methodology"]["status"] == "REQUEST_REQUIRED_NOT_COMPLETE"
    assert gate["account_eligibility"]["status"] == "UNRESOLVED_NO_ACCOUNT_MUTATION"
    assert payload["instrument"]["isin"] == "LU3307218399"
    assert payload["instrument"]["con_id"] == 895175677


def test_bnp_gate_rejects_widened_authority_and_pilot_readiness(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["authority"]["orders"] = True
    payload["aggregate_results"]["capital_authority_present"] = True
    payload["aggregate_results"]["pilot_readiness"] = "PILOT_READY"
    path = _write_tmp(tmp_path, payload)

    issues = bnp.validate_bnp_next_gate(path)

    assert "authority must exactly match BNP next-gate authority" in issues
    assert "aggregate_results.capital_authority_present must be false" in issues
    assert "aggregate_results.pilot_readiness must be NOT_READY_FOR_PILOT" in issues


def test_bnp_gate_enforces_source_hashes(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["source_references"]["bnp_product_roster"]["sha256"] = "0" * 64
    path = _write_tmp(tmp_path, payload)

    issues = bnp.validate_bnp_next_gate(path)

    assert "source reference bnp_product_roster sha256 mismatch" in issues
