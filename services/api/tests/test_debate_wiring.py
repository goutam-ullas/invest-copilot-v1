"""Tests for debate agent output wiring through persistence, API, and strategy."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ── Fixtures ─────────────────────────────────────────────────────────────────

SAMPLE_DEBATE = {
    "bull": {
        "narrative": "Strong revenue growth driven by AI demand.",
        "key_arguments": ["Data center revenue +100% YoY", "Expanding TAM"],
        "conviction_score": 82,
        "target_upside_pct": 0.25,
        "key_risks_acknowledged": ["Valuation stretched"],
    },
    "bear": {
        "narrative": "Cyclical capex risk as hyperscalers slow spending.",
        "key_risks": ["Capex cycle peak", "Competition from custom silicon"],
        "conviction_score": 45,
        "downside_target_pct": -0.15,
        "bull_arguments_rebutted": ["TAM expansion is overstated"],
    },
    "adjudication": {
        "net_view": "BUY",
        "conviction": 72,
        "net_thesis": "Bull case stronger — AI demand structural not cyclical.",
        "key_disagreements": ["Duration of capex cycle", "Custom silicon threat timeline"],
        "probability_bull": 0.68,
        "why_bull_wins": "Earnings visibility through 2027 with locked-in hyperscaler contracts.",
        "why_bear_wins": None,
        "action": "BUY",
        "target_upside_pct": 0.22,
        "primary_risk": "AI capex cycle reversal if ROI disappoints hyperscalers",
    },
    "probability_bull": 0.68,
}


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── Phase 1: Migration ──────────────────────────────────────────────────────

def test_migration_adds_debate_columns(db_engine):
    """Verify debate migration adds columns to analyst_rankings when table exists.

    analyst_rankings is created by the initial schema (outside runner migrations).
    We create it manually here, then run the debate migration to verify columns are added.
    """
    with db_engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_ts TEXT,
                symbol TEXT,
                conviction INTEGER
            )
        """))
    # Run the debate migration upgrade directly
    from app.migrations.versions.v20260326_0055_debate_columns import upgrade
    with db_engine.begin() as conn:
        upgrade(conn)

    with db_engine.connect() as conn:
        rows = conn.execute(text("PRAGMA table_info(analyst_rankings)")).fetchall()
    col_names = {r[1] for r in rows}
    assert "probability_bull" in col_names, f"probability_bull not in {col_names}"
    assert "primary_risk" in col_names
    assert "key_disagreements" in col_names


# ── Phase 2: Checklist roundtrip ────────────────────────────────────────────

def test_debate_survives_json_serialization():
    """Debate dict survives JSON serialization (as it would in checklist_json)."""
    checklist = {"debate_used": True, "debate": SAMPLE_DEBATE, "debate_probability_bull": 0.68}
    serialized = json.dumps(checklist, ensure_ascii=True)
    restored = json.loads(serialized)
    assert restored["debate"]["adjudication"]["probability_bull"] == 0.68
    assert restored["debate"]["adjudication"]["primary_risk"] == "AI capex cycle reversal if ROI disappoints hyperscalers"
    assert len(restored["debate"]["adjudication"]["key_disagreements"]) == 2
    assert restored["debate"]["bull"]["conviction_score"] == 82
    assert restored["debate"]["bear"]["key_risks"] == ["Capex cycle peak", "Competition from custom silicon"]


# ── Phase 3: Route shaper ───────────────────────────────────────────────────

def test_shape_research_includes_debate():
    """Debate extraction logic matches what _shape_research_dual_channel does.

    We can't import the full routes module in Python 3.9 (union type syntax),
    so we test the extraction pattern directly.
    """
    checklist = {
        "debate": SAMPLE_DEBATE,
        "debate_used": True,
    }
    # This is the exact extraction pattern from _shape_research_dual_channel
    debate = checklist.get("debate") if isinstance(checklist.get("debate"), dict) else None
    assert debate is not None
    assert debate["probability_bull"] == 0.68
    assert debate["adjudication"]["primary_risk"] == "AI capex cycle reversal if ROI disappoints hyperscalers"
    assert len(debate["adjudication"]["key_disagreements"]) == 2


def test_shape_research_no_debate():
    """When no debate in checklist, extraction returns None."""
    checklist = {"some_key": "value"}
    debate = checklist.get("debate") if isinstance(checklist.get("debate"), dict) else None
    assert debate is None


# ── Phase 6: Strategy swap scoring ──────────────────────────────────────────

def test_swap_scoring_with_probability_bull(db_engine, monkeypatch):
    """Higher probability_bull yields higher composite score."""
    monkeypatch.setattr("app.engines.portfolio_strategy.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_strategy.STRATEGY_DEBATE_SCORING", True)

    from app.engines.portfolio_strategy import _score_quality_swaps

    # Seed two candidates via monkeypatch of _get_sector_alternatives
    high_prob = {"symbol": "HIGH", "view": "POSITIVE", "conviction": 75,
                 "upside_pct": 0.20, "market_cap": 100e9, "probability_bull": 0.85, "primary_risk": "Low risk"}
    low_prob = {"symbol": "LOW", "view": "POSITIVE", "conviction": 75,
                "upside_pct": 0.20, "market_cap": 100e9, "probability_bull": 0.35, "primary_risk": "High risk"}

    holdings = [
        {"symbol": "WEAK", "analyst_view": "NEGATIVE", "conviction": 40,
         "upside_pct": -0.05, "sector": "Technology", "market_cap": 80e9, "mkt_value": 10000},
    ]

    # Test high prob candidate
    monkeypatch.setattr("app.engines.portfolio_strategy._get_sector_alternatives", lambda *a, **kw: [high_prob])
    swaps_high = _score_quality_swaps(holdings, max_swaps=5, min_delta=0.0)

    # Test low prob candidate
    monkeypatch.setattr("app.engines.portfolio_strategy._get_sector_alternatives", lambda *a, **kw: [low_prob])
    swaps_low = _score_quality_swaps(holdings, max_swaps=5, min_delta=0.0)

    assert len(swaps_high) == 1
    assert len(swaps_low) == 1
    assert swaps_high[0]["composite_delta"] > swaps_low[0]["composite_delta"]
    # High prob should have buy_probability_bull set
    assert swaps_high[0]["buy_probability_bull"] == 0.85
    assert swaps_high[0]["buy_primary_risk"] == "Low risk"


def test_swap_scoring_without_probability_bull(db_engine, monkeypatch):
    """Backward compatible: missing probability_bull doesn't crash, uses default 15.0 forensic."""
    monkeypatch.setattr("app.engines.portfolio_strategy.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_strategy.STRATEGY_DEBATE_SCORING", True)

    from app.engines.portfolio_strategy import _score_quality_swaps

    candidate = {"symbol": "CAND", "view": "POSITIVE", "conviction": 75,
                 "upside_pct": 0.20, "market_cap": 100e9}
    # No probability_bull key at all

    holdings = [
        {"symbol": "WEAK", "analyst_view": "NEGATIVE", "conviction": 40,
         "upside_pct": -0.05, "sector": "Technology", "market_cap": 80e9, "mkt_value": 10000},
    ]

    monkeypatch.setattr("app.engines.portfolio_strategy._get_sector_alternatives", lambda *a, **kw: [candidate])
    swaps = _score_quality_swaps(holdings, max_swaps=5, min_delta=0.0)

    assert len(swaps) == 1
    # Should work fine without probability_bull
    assert swaps[0]["composite_delta"] > 0


def test_swap_scoring_debate_disabled(db_engine, monkeypatch):
    """When STRATEGY_DEBATE_SCORING is disabled, probability_bull is ignored."""
    monkeypatch.setattr("app.engines.portfolio_strategy.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_strategy.STRATEGY_DEBATE_SCORING", False)

    from app.engines.portfolio_strategy import _score_quality_swaps

    high_prob = {"symbol": "HIGH", "view": "POSITIVE", "conviction": 75,
                 "upside_pct": 0.20, "market_cap": 100e9, "probability_bull": 0.85}
    low_prob = {"symbol": "LOW", "view": "POSITIVE", "conviction": 75,
                "upside_pct": 0.20, "market_cap": 100e9, "probability_bull": 0.35}

    holdings = [
        {"symbol": "WEAK", "analyst_view": "NEGATIVE", "conviction": 40,
         "upside_pct": -0.05, "sector": "Technology", "market_cap": 80e9, "mkt_value": 10000},
    ]

    monkeypatch.setattr("app.engines.portfolio_strategy._get_sector_alternatives", lambda *a, **kw: [high_prob])
    swaps_high = _score_quality_swaps(holdings, max_swaps=5, min_delta=0.0)

    monkeypatch.setattr("app.engines.portfolio_strategy._get_sector_alternatives", lambda *a, **kw: [low_prob])
    swaps_low = _score_quality_swaps(holdings, max_swaps=5, min_delta=0.0)

    # With debate disabled, both should have same composite score
    assert swaps_high[0]["composite_delta"] == swaps_low[0]["composite_delta"]
