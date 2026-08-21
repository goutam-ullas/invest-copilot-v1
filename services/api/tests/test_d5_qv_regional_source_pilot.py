from __future__ import annotations

import json

import pytest

from app.fund_policy import d5_qv_regional_source_pilot as pilot


def _index(count=1):
    return {
        "meta": {"count": count},
        "data": [] if count == 0 else [{"attributes": {
            "sha256": "a" * 64, "json_url": "/sample.json", "warning_count": 0,
            "error_count": 0, "inconsistency_count": 0, "country": "NL",
            "fxo_id": "sample", "processed": "2026-08-01", "period_end": "2025-12-31",
        }}],
    }


def test_index_summary_accepts_bounded_and_empty_results():
    assert pilot.summarize_filing_index("NL", _index())["filing_count"] == 1
    assert pilot.summarize_filing_index("DE", _index(0)) == {
        "country": "DE", "filing_count": 0, "latest": None,
    }


def test_xbrl_summary_records_presence_without_values():
    payload = {"facts": {
        "one": {"value": "100", "dimensions": {"concept": "ifrs-full:Revenue"}},
        "two": {"value": "50", "dimensions": {"concept": "issuer:Custom"}},
    }}
    raw = json.dumps(payload).encode()
    result = pilot.summarize_xbrl_json("NL", payload, raw)
    assert result["field_presence"]["revenue"] is True
    assert result["field_presence"]["assets"] is False
    assert result["economic_values_retained"] is False
    assert result["extension_fact_count"] == 1


def test_malformed_facts_and_unexpected_edinet_status_fail_closed():
    with pytest.raises(ValueError, match="facts"):
        pilot.summarize_xbrl_json("NL", {"facts": {}}, b"{}")
    with pytest.raises(ValueError, match="unexpected"):
        pilot.summarize_edinet_probe(200, {"StatusCode": 200})
    assert pilot.summarize_edinet_probe(200, {"StatusCode": 401})["status"] == "SUBSCRIPTION_KEY_REQUIRED"
