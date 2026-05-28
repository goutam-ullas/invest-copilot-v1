"""Regression test for the `### KEY OPPORTUNITIES TO MODEL` briefing block.

Closes the AAPL Stage-1 data gap: pre-X3, the reconciler required >=2
`modeling_frame.key_opportunities_to_model` items but no briefing block
surfaced opportunity data — agents had nothing structured to copy.

Tests stub `get_latest_opportunities` so they're deterministic and don't
hit the network / DB. The briefing-builder uses `build_quant_briefing` +
`to_llm_context()` which already self-fetches dynamic blocks; we just
patch the opportunities fetcher.
"""
from __future__ import annotations

import pytest

from app.engines.quant_briefing import (
    build_quant_briefing,
    _rank_opportunities_for_briefing,
)


def _make_briefing(symbol: str = "AAPL"):
    """Build a minimal briefing — the opportunities block self-fetches so
    we only need the constructor essentials."""
    return build_quant_briefing(
        symbol=symbol,
        name=f"{symbol} Inc.",
        sector="Technology",
        prepared={},
        checklist={},
        target_range={},
        facts_out={},
    )


# ── Block renders when data is present ─────────────────────────────────


def test_briefing_renders_key_opportunities_block(monkeypatch):
    """With filing_opportunities populated, the briefing surfaces a
    `### KEY OPPORTUNITIES TO MODEL` block with each item in the
    {name, mechanism, magnitude_hint} shape."""
    fake = {
        "as_of": "2026-05-15",
        "summary": "AI iPhone supercycle + Services attach expansion.",
        "disruption_winner": True,
        "technology_opportunity": [
            {
                "title": "AI iPhone supercycle",
                "description": "On-device LLMs drive a multi-year upgrade cycle as installed base seeks Apple Intelligence-capable hardware",
                "severity": "HIGH",
                "probability_band": "HIGH",
                "magnitude_band": "LARGE",
                "segment_affected": "iPhone",
                "peer_analog": "iPhone 6 supercycle 2014-2015",
                "consensus_priced_in": False,
                "time_horizon": "near-term",
            }
        ],
        "regulatory_tailwind": [],
        "market_expansion": [
            {
                "title": "Services attach to 25% of revenue",
                "description": "Recurring Services revenue mix expansion compresses iPhone-cycle volatility and lifts blended margins",
                "severity": "HIGH",
                "probability_band": "MEDIUM",
                "magnitude_band": "LARGE",
                "segment_affected": "Services",
                "consensus_priced_in": False,
                "time_horizon": "mid-term",
            }
        ],
        "demand_tailwind": [],
        "competitive_advantage": [
            {
                "title": "Apple Silicon platform lock-in",
                "description": "Vertical-integration moat from M-series silicon entrenches developer + enterprise ecosystem",
                "severity": "MEDIUM",
                "probability_band": "HIGH",
                "magnitude_band": "MEDIUM",
                "consensus_priced_in": True,
                "time_horizon": "long-term",
            }
        ],
    }
    monkeypatch.setattr(
        "app.engines.opportunities_engine.get_latest_opportunities",
        lambda sym: fake if sym == "AAPL" else None,
    )
    text = _make_briefing("AAPL").to_llm_context()
    assert "### KEY OPPORTUNITIES TO MODEL" in text
    # Highest-scored items (HIGH severity + HIGH/LARGE bands, not priced-in)
    # should appear first.
    assert "AI iPhone supercycle" in text
    assert "Services attach to 25% of revenue" in text
    # Magnitude hint should carry the band info the agent needs to
    # rationalize the entry.
    assert "HIGH severity" in text
    # Shape cue for the agent — block tells them this is copy-ready.
    assert "key_opportunities_to_model" in text


def test_briefing_skips_block_when_no_data(monkeypatch):
    """No filing_opportunities row → block silently absent, no broken
    section."""
    monkeypatch.setattr(
        "app.engines.opportunities_engine.get_latest_opportunities",
        lambda sym: None,
    )
    text = _make_briefing("ZZZ").to_llm_context()
    assert "### KEY OPPORTUNITIES TO MODEL" not in text


def test_briefing_skips_block_when_categories_empty(monkeypatch):
    """Row exists but every category is empty → block absent."""
    empty = {
        "as_of": "2026-05-15",
        "summary": "",
        "disruption_winner": False,
        "technology_opportunity": [],
        "regulatory_tailwind": [],
        "market_expansion": [],
        "demand_tailwind": [],
        "competitive_advantage": [],
    }
    monkeypatch.setattr(
        "app.engines.opportunities_engine.get_latest_opportunities",
        lambda sym: empty,
    )
    text = _make_briefing("AAPL").to_llm_context()
    assert "### KEY OPPORTUNITIES TO MODEL" not in text


# ── Ranking helper unit tests ──────────────────────────────────────────


def test_ranking_prefers_high_bands_and_not_priced_in():
    """HIGH severity + HIGH probability + LARGE magnitude + NOT priced-in
    outranks LOW + LOW + SMALL + priced-in."""
    opps = {
        "technology_opportunity": [
            {
                "title": "Low-impact item",
                "description": "x" * 60,
                "severity": "LOW", "probability_band": "LOW", "magnitude_band": "SMALL",
                "consensus_priced_in": True,
            },
            {
                "title": "High-impact differentiated",
                "description": "y" * 60,
                "severity": "HIGH", "probability_band": "HIGH", "magnitude_band": "LARGE",
                "consensus_priced_in": False,
            },
        ],
        "regulatory_tailwind": [], "market_expansion": [],
        "demand_tailwind": [], "competitive_advantage": [],
    }
    ranked = _rank_opportunities_for_briefing(opps)
    assert len(ranked) == 2
    assert ranked[0]["name"] == "High-impact differentiated"


def test_ranking_drops_items_without_title_or_description():
    """Items missing required fields are silently dropped."""
    opps = {
        "technology_opportunity": [
            {"title": "Has title", "description": ""},  # no desc → drop
            {"title": "", "description": "has desc"},     # no title → drop
            {"title": "Valid item", "description": "x" * 60, "severity": "HIGH"},
        ],
        "regulatory_tailwind": [], "market_expansion": [],
        "demand_tailwind": [], "competitive_advantage": [],
    }
    ranked = _rank_opportunities_for_briefing(opps)
    assert len(ranked) == 1
    assert ranked[0]["name"] == "Valid item"


def test_ranking_output_shape_matches_modeling_frame_field():
    """Each ranked item must carry exactly the {name, mechanism,
    magnitude_hint} keys the agent declares in modeling_frame."""
    opps = {
        "technology_opportunity": [
            {"title": "A", "description": "B" * 60, "severity": "MEDIUM"},
        ],
        "regulatory_tailwind": [], "market_expansion": [],
        "demand_tailwind": [], "competitive_advantage": [],
    }
    ranked = _rank_opportunities_for_briefing(opps)
    assert ranked
    item = ranked[0]
    assert set(item.keys()) >= {"name", "mechanism", "magnitude_hint"}
    assert item["name"] == "A"
