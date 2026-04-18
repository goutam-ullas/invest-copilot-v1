"""Tests for opportunities_engine.

Offline tests — no LLM calls. Structure mirrors
test_risk_factors_engine.py because the two engines are intentional
symmetric counterparts.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# _normalize_response
# ---------------------------------------------------------------------------

def test_normalize_response_accepts_clean_dict():
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "technology_opportunity": [
            {"title": "AI platform leverage", "description": "Gen AI drives 40% capex growth.",
             "severity": "HIGH"},
        ],
        "regulatory_tailwind": [],
        "market_expansion": [],
        "demand_tailwind": [],
        "competitive_advantage": [],
        "disruption_winner": True,
        "summary": "AI compute tailwind is the dominant forward opportunity.",
    }
    out = _normalize_response(raw)
    assert out["disruption_winner"] is True
    assert out["summary"].startswith("AI compute")
    assert len(out["technology_opportunity"]) == 1
    assert out["technology_opportunity"][0]["severity"] == "HIGH"
    assert out["regulatory_tailwind"] == []


def test_normalize_response_parses_string_encoded_lists():
    """Haiku occasionally stringifies list-typed fields."""
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "technology_opportunity": '[{"title": "x", "description": "y", "severity": "high"}]',
        "regulatory_tailwind": "not-json-at-all",
        "disruption_winner": False,
    }
    out = _normalize_response(raw)
    assert len(out["technology_opportunity"]) == 1
    assert out["technology_opportunity"][0]["severity"] == "HIGH"
    assert out["regulatory_tailwind"] == []


def test_normalize_response_caps_each_category_to_5():
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "demand_tailwind": [
            {"title": f"tailwind{i}", "description": "d", "severity": "MEDIUM"}
            for i in range(10)
        ],
    }
    out = _normalize_response(raw)
    assert len(out["demand_tailwind"]) == 5


def test_normalize_response_rejects_malformed_items():
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "market_expansion": [
            {"title": "ok", "description": "d"},
            {"title": "no-desc"},
            {"description": "no-title"},
            "not-a-dict",
        ],
    }
    out = _normalize_response(raw)
    assert len(out["market_expansion"]) == 1
    assert out["market_expansion"][0]["severity"] == "MEDIUM"


def test_normalize_response_coerces_severity_case():
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "competitive_advantage": [
            {"title": "a", "description": "b", "severity": "high"},
            {"title": "c", "description": "d", "severity": "Medium"},
            {"title": "e", "description": "f", "severity": "weird"},
        ],
    }
    out = _normalize_response(raw)
    assert [r["severity"] for r in out["competitive_advantage"]] == [
        "HIGH", "MEDIUM", "MEDIUM",
    ]


def test_normalize_response_fills_all_five_categories():
    """Missing categories get empty-list defaults for safe iteration."""
    from app.engines.opportunities_engine import _normalize_response

    out = _normalize_response({})
    for cat in (
        "technology_opportunity", "regulatory_tailwind", "market_expansion",
        "demand_tailwind", "competitive_advantage",
    ):
        assert out[cat] == []
    assert out["disruption_winner"] is False
    assert out["summary"] == ""


# ---------------------------------------------------------------------------
# Symmetry with risk_factors_engine
# ---------------------------------------------------------------------------

def test_opportunities_schema_mirrors_risks():
    """The two engines must expose the same API shape so downstream
    consumers (researcher, bull_champion) can handle them symmetrically."""
    import app.engines.opportunities_engine as oe
    import app.engines.risk_factors_engine as rfe

    # Both engines expose the same public names
    expected = {
        "extract_opportunities": "extract_risks",  # or vice versa
    }
    _ = expected  # structural check below

    for name in ("get_latest_opportunities",):
        assert hasattr(oe, name), f"opportunities_engine missing {name}"
    for name in ("get_latest_risks",):
        assert hasattr(rfe, name), f"risk_factors_engine missing {name}"

    # Both have a flag constant with the same pattern
    assert hasattr(oe, "OPPORTUNITIES_ENABLED")
    assert hasattr(rfe, "RISK_FACTORS_ENABLED")

    # Both have a batch runner named run_*_refresh
    assert hasattr(oe, "run_opportunities_refresh")
    assert hasattr(rfe, "run_risk_factors_refresh")


# ---------------------------------------------------------------------------
# Flag-off guarantees
# ---------------------------------------------------------------------------

def test_extract_opportunities_noop_when_flag_off(monkeypatch):
    """With OPPORTUNITIES_ENABLED unset, extract_opportunities returns
    immediately with reason='flag_off' and does not touch the DB or
    call the LLM."""
    import app.engines.opportunities_engine as oe

    monkeypatch.setattr(oe, "OPPORTUNITIES_ENABLED", False)
    result = oe.extract_opportunities("AAPL")
    assert result == {"ok": False, "symbol": "AAPL", "persisted": False, "reason": "flag_off"}


def test_run_opportunities_refresh_noop_when_flag_off(monkeypatch):
    import app.engines.opportunities_engine as oe

    monkeypatch.setattr(oe, "OPPORTUNITIES_ENABLED", False)
    result = oe.run_opportunities_refresh()
    assert result == {"ok": True, "skipped": True, "reason": "flag_off"}


# ---------------------------------------------------------------------------
# Phase 4: enriched schema fields (mirror of risk_factors_engine tests)
# ---------------------------------------------------------------------------

def test_normalize_response_phase4_enriched_round_trip():
    """Opportunities carry the same Phase 4 enrichment as risks."""
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "technology_opportunity": [
            {
                "title": "AI compute mix shift",
                "description": "Data-center capex cycle benefits semi equipment.",
                "severity": "HIGH",
                "probability_band": "HIGH",
                "magnitude_band": "LARGE",
                "segment_affected": "Foundry segment revenue",
                "peer_analog": "NVIDIA 2022-2024: data-center revenue +500% in 2yr",
                "consensus_priced_in": True,  # street already revising for this
                "time_horizon": "medium",
            },
        ],
        "disruption_winner": True,
        "summary": "AI compute is the dominant forward tailwind.",
    }
    out = _normalize_response(raw)
    item = out["technology_opportunity"][0]
    assert item["probability_band"] == "HIGH"
    assert item["magnitude_band"] == "LARGE"
    assert item["segment_affected"] == "Foundry segment revenue"
    assert item["peer_analog"].startswith("NVIDIA")
    assert item["consensus_priced_in"] is True
    assert item["time_horizon"] == "medium"


def test_get_opportunity_base_rate_values():
    """Phase 5b: opportunity priors bounded and well-formed."""
    from app.engines.opportunities_engine import (
        get_opportunity_base_rate, OPPORTUNITY_BASE_RATES,
    )
    for cat, severities in OPPORTUNITY_BASE_RATES.items():
        for sev, rate in severities.items():
            assert 0.0 < rate < 0.45, f"{cat}.{sev}={rate} out of range"

    assert get_opportunity_base_rate("demand_tailwind", "HIGH") == 0.25
    assert get_opportunity_base_rate("regulatory_tailwind", "HIGH") == 0.30
    # Unknown → neutral prior (slightly below risks' 0.10 because
    # management overstates opportunities more than risks)
    assert get_opportunity_base_rate("unknown", "HIGH") == 0.08


def test_normalize_response_phase4_defaults_when_missing():
    """Legacy pre-Phase-4 rows get sensible defaults."""
    from app.engines.opportunities_engine import _normalize_response

    raw = {
        "market_expansion": [
            {"title": "TAM growth", "description": "Expansion into EU.", "severity": "MEDIUM"},
        ],
    }
    out = _normalize_response(raw)
    item = out["market_expansion"][0]
    assert item["probability_band"] == "MEDIUM"
    assert item["segment_affected"] == "aggregate growth"
    assert item["peer_analog"] == "none"
    assert item["consensus_priced_in"] is False
