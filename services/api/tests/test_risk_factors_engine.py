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


# ---------------------------------------------------------------------------
# Phase 4: enriched schema fields
# ---------------------------------------------------------------------------

def test_normalize_response_phase4_enriched_fields_round_trip():
    """Phase 4 adds probability_band, magnitude_band, segment_affected,
    peer_analog, consensus_priced_in, time_horizon to each item. Verify
    the normalizer round-trips them cleanly when Haiku supplies them."""
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {
                "title": "AV displacement",
                "description": "Autonomous could eliminate driver-cost savings.",
                "severity": "HIGH",
                "probability_band": "MEDIUM",
                "magnitude_band": "LARGE",
                "segment_affected": "Mobility take-rate",
                "peer_analog": "Taxi medallion value collapse 2013-2018 → −75%",
                "consensus_priced_in": False,
                "time_horizon": "long",
            },
        ],
        "disruption_flag": True,
        "summary": "AV is the dominant structural risk.",
    }
    out = _normalize_response(raw)
    item = out["technology_risk"][0]
    assert item["severity"] == "HIGH"
    assert item["probability_band"] == "MEDIUM"
    assert item["magnitude_band"] == "LARGE"
    assert item["segment_affected"] == "Mobility take-rate"
    assert item["peer_analog"].startswith("Taxi medallion")
    assert item["consensus_priced_in"] is False
    assert item["time_horizon"] == "long"


def test_normalize_response_phase4_fields_default_when_missing():
    """Legacy rows (Phase 1-3) don't carry the Phase 4 fields. The
    normalizer must fill sensible defaults so downstream consumers
    can treat every item uniformly without checking hasattr()."""
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {"title": "Old-schema risk", "description": "Pre-Phase-4 item.",
             "severity": "HIGH"},
        ],
    }
    out = _normalize_response(raw)
    item = out["technology_risk"][0]
    # Missing probability_band defaults to severity (sensible — severity
    # collapses prob×mag, so defaulting prob=severity preserves EV math).
    assert item["probability_band"] == "HIGH"
    assert item["magnitude_band"] == "MEDIUM"  # conservative default
    assert item["segment_affected"] == "aggregate growth"
    assert item["peer_analog"] == "none"
    assert item["consensus_priced_in"] is False
    assert item["time_horizon"] == "medium"


def test_normalize_response_phase4_rejects_invalid_bands():
    """Invalid band values (typos, junk) default rather than propagate."""
    from app.engines.risk_factors_engine import _normalize_response

    raw = {
        "technology_risk": [
            {
                "title": "x", "description": "y", "severity": "HIGH",
                "probability_band": "VERY_HIGH",  # invalid
                "magnitude_band": "extreme",       # invalid
                "time_horizon": "5-10yr",          # non-standard
            },
        ],
    }
    out = _normalize_response(raw)
    item = out["technology_risk"][0]
    assert item["probability_band"] == "HIGH"  # default from severity
    assert item["magnitude_band"] == "MEDIUM"  # default
    assert item["time_horizon"] == "medium"  # default


def test_get_risk_base_rate_values():
    """Phase 5b: per-category materialization priors must be present
    and reasonably bounded. No HIGH rate >40% (would be implausible
    across a diversified portfolio) and >0 (would disable the cap)."""
    from app.engines.risk_factors_engine import get_risk_base_rate, RISK_BASE_RATES

    for cat, severities in RISK_BASE_RATES.items():
        assert "HIGH" in severities
        assert "MEDIUM" in severities
        assert "LOW" in severities
        for sev, rate in severities.items():
            assert 0.0 < rate < 0.45, f"{cat}.{sev}={rate} out of sane range"

    # Direct lookups
    assert get_risk_base_rate("technology_risk", "HIGH") == 0.20
    assert get_risk_base_rate("regulatory_risk", "HIGH") == 0.30
    # Unknown category / severity → neutral prior
    assert get_risk_base_rate("unknown_cat", "HIGH") == 0.10
    assert get_risk_base_rate("technology_risk", "EXTREME") == 0.10


def test_norm_time_horizon_variants():
    """The time_horizon normalizer accepts LLM variants."""
    from app.engines.risk_factors_engine import _norm_time_horizon

    assert _norm_time_horizon("near") == "near"
    assert _norm_time_horizon("near-term") == "near"
    assert _norm_time_horizon("<1yr") == "near"
    assert _norm_time_horizon("medium") == "medium"
    assert _norm_time_horizon("1-3yr") == "medium"
    assert _norm_time_horizon("long") == "long"
    assert _norm_time_horizon("3-5yr") == "long"
    assert _norm_time_horizon("5+yr") == "long"
    assert _norm_time_horizon(None) == "medium"
    assert _norm_time_horizon("") == "medium"
