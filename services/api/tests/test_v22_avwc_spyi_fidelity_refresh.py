from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import v22_avwc_spyi_fidelity_refresh as fidelity


pytestmark = pytest.mark.unit


def _payload():
    with fidelity.DEFAULT_RECEIPT_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_tmp(tmp_path, payload):
    path = tmp_path / "avwc-spyi-fidelity-refresh.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def test_fidelity_refresh_is_valid_and_not_pilot_ready():
    payload = _payload()
    summary = fidelity.summarize_fidelity_refresh()

    assert fidelity.validate_fidelity_refresh() == []
    assert payload["authority"] == fidelity.AUTHORITY
    assert summary["pilot_readiness"] == "NOT_READY_FOR_PILOT"
    assert summary["capital_authority_present"] is False
    assert summary["attribution_status"] == "PARTIAL_OVERLAP_INFERENCE_ONLY"


def test_same_day_holdings_and_partial_attribution_are_recorded():
    payload = _payload()
    holdings = payload["measurements"]["holdings"]
    attribution = payload["measurements"]["country_sector_attribution"]
    fidelity_block = payload["measurements"]["valuation_profitability_fidelity"]

    assert holdings["as_of_gap_days"] == 0
    assert holdings["avwc_security_count"] > 2000
    assert holdings["spyi_security_count"] > 4000
    assert attribution["direct_avwc_country_sector_available"] is False
    assert attribution["mapped_avwc_weight_percent"] > 50
    assert fidelity_block["status"] == "MANDATE_LEVEL_SUPPORTED_SECURITY_LEVEL_UNMEASURED"


def test_fidelity_refresh_rejects_widened_authority(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["authority"]["allocation"] = True
    payload["aggregate_results"]["capital_authority_present"] = True
    payload["aggregate_results"]["pilot_readiness"] = "PILOT_READY"
    path = _write_tmp(tmp_path, payload)

    issues = fidelity.validate_fidelity_refresh(path)

    assert "authority must exactly match AVWC/SPYI fidelity authority" in issues
    assert "aggregate_results.capital_authority_present must be false" in issues
    assert "aggregate_results.pilot_readiness must be NOT_READY_FOR_PILOT" in issues


def test_fidelity_refresh_enforces_source_hashes(tmp_path):
    payload = copy.deepcopy(_payload())
    payload["sources"][0]["sha256"] = "0" * 64
    path = _write_tmp(tmp_path, payload)

    issues = fidelity.validate_fidelity_refresh(path)

    assert any("source sha256 mismatch" in issue for issue in issues)
