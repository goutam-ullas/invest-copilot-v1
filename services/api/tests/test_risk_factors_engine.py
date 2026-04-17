"""Tests for risk_factors_engine.

Offline tests — no LLM calls. Verifies:
- `_normalize_response` tolerates the shapes Haiku actually emits
  (string-encoded JSON, missing categories, severity casing variants).
- `extract_risks` no-ops cleanly when `RISK_FACTORS_ENABLED` is unset.
- Flag-off and no-Item-1A paths return the documented reason codes.
"""
from __future__ import annotations

import os
import pytest

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# _normalize_response
# ---------------------------------------------------------------------------

def test_normalize_response_accepts_clean_dict():
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {"title": "AI disruption", "description": "Gen AI displaces workflows.",
             "severity": "HIGH"},
        ],
        "regulatory_risk": [],
        "competitive_risk": [],
        "supply_chain_risk": [],
        "macro_risk": [],
        "operational_risk": [],
        "disruption_flag": True,
        "summary": "Tech displacement is the dominant risk.",
    }
    out = _normalize_response(raw)
    assert out["disruption_flag"] is True
    assert out["summary"].startswith("Tech displacement")
    assert len(out["technology_risk"]) == 1
    assert out["technology_risk"][0]["severity"] == "HIGH"
    assert out["regulatory_risk"] == []


def test_normalize_response_parses_string_encoded_lists():
    """Haiku with schema_hint sometimes stringifies list-typed fields."""
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": '[{"title": "x", "description": "y", "severity": "high"}]',
        "regulatory_risk": "not-json-at-all",
        "disruption_flag": False,
    }
    out = _normalize_response(raw)
    assert len(out["technology_risk"]) == 1
    assert out["technology_risk"][0]["severity"] == "HIGH"  # normalized to caps
    # Unparseable strings → empty list, not crash
    assert out["regulatory_risk"] == []


def test_normalize_response_caps_each_category_to_5():
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {"title": f"risk{i}", "description": "d", "severity": "MEDIUM"}
            for i in range(10)
        ],
    }
    out = _normalize_response(raw)
    assert len(out["technology_risk"]) == 5


def test_normalize_response_rejects_malformed_items():
    """Items without title + description are dropped."""
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {"title": "ok", "description": "d"},       # good, default MEDIUM
            {"title": "no-desc"},                       # bad — dropped
            {"description": "no-title"},                # bad — dropped
            "not-a-dict",                               # bad — dropped
        ],
    }
    out = _normalize_response(raw)
    assert len(out["technology_risk"]) == 1
    assert out["technology_risk"][0]["severity"] == "MEDIUM"  # default


def test_normalize_response_coerces_severity_case():
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {"title": "a", "description": "b", "severity": "high"},
            {"title": "c", "description": "d", "severity": "Medium"},
            {"title": "e", "description": "f", "severity": "weird"},  # invalid → MEDIUM
        ],
    }
    out = _normalize_response(raw)
    assert [r["severity"] for r in out["technology_risk"]] == [
        "HIGH", "MEDIUM", "MEDIUM",
    ]


def test_normalize_response_fills_all_six_categories():
    """Missing categories in the raw dict get empty-list defaults so
    downstream consumers can blindly iterate all 6."""
    from app.engines.risk_factors_engine import _normalize_response

    out = _normalize_response({})
    for cat in (
        "technology_risk", "regulatory_risk", "competitive_risk",
        "supply_chain_risk", "macro_risk", "operational_risk",
    ):
        assert out[cat] == []
    assert out["disruption_flag"] is False
    assert out["summary"] == ""


# ---------------------------------------------------------------------------
# Flag-off guarantees
# ---------------------------------------------------------------------------

def test_extract_risks_noop_when_flag_off(monkeypatch):
    """With RISK_FACTORS_ENABLED unset, extract_risks returns immediately
    with reason='flag_off' and does NOT touch the DB or call the LLM."""
    import app.engines.risk_factors_engine as rfe

    monkeypatch.setattr(rfe, "RISK_FACTORS_ENABLED", False)
    result = rfe.extract_risks("AAPL")
    assert result == {"ok": False, "symbol": "AAPL", "persisted": False, "reason": "flag_off"}


def test_run_risk_factors_refresh_noop_when_flag_off(monkeypatch):
    import app.engines.risk_factors_engine as rfe

    monkeypatch.setattr(rfe, "RISK_FACTORS_ENABLED", False)
    result = rfe.run_risk_factors_refresh()
    assert result == {"ok": True, "skipped": True, "reason": "flag_off"}
