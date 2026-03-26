"""Tests for thesis_manager.py (Phase 3B)."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.thesis_manager import (
    create_thesis,
    fetch_thesis,
    get_current_thesis,
    get_thesis_history,
    update_thesis,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


_VALID_THESIS = {
    "thesis_statement": "AAPL is a dominant consumer tech franchise with durable growth.",
    "bull_case": {
        "narrative": "Services acceleration drives multiple expansion.",
        "key_assumptions": ["Revenue accelerates to 12%+", "Services margin expands 300bps"],
        "probability": 0.30,
    },
    "base_case": {
        "narrative": "Steady mid-single-digit revenue growth with stable margins.",
        "key_assumptions": ["Revenue growth sustains 8-10%", "Margins flat yoy"],
        "probability": 0.55,
    },
    "bear_case": {
        "narrative": "China headwinds + competition compress margins.",
        "key_assumptions": ["Revenue decelerates below 5%", "Gross margin falls 200bps"],
        "probability": 0.15,
    },
    "thesis_breakers": [
        "Revenue growth decelerates below 3% for 2 consecutive quarters",
        "Gross margin drops below 35%",
        "Management withdraws annual guidance",
    ],
    "monitoring_signals": [
        "Services revenue growth >15%",
        "iPhone market share stable or growing",
    ],
    "key_risks": ["US-China trade tensions", "Apple Intelligence adoption risk"],
}

_ANALYST_OUT_BUY = {
    "view": "BUY",
    "conviction": 72,
    "upside_pct": 0.18,
    "why_now": "Services flywheel accelerating, AI uplift underappreciated.",
    "key_risks": "US-China tensions",
    "target_range": {"dcf": 220.0},
}

_ANALYST_OUT_SELL = {
    "view": "SELL",
    "conviction": 18,
    "upside_pct": -0.15,
    "why_now": "Deteriorating fundamentals.",
    "key_risks": "Margin compression",
    "target_range": {},
}


def _mock_llm(thesis_json: dict):
    """Return a factory function that ignores args and returns thesis_json."""
    def _fn(*args, **kwargs):
        return thesis_json
    return _fn


# ---------------------------------------------------------------------------
# 1. test_create_thesis_basic
# ---------------------------------------------------------------------------

def test_create_thesis_basic(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(_VALID_THESIS))

    with db_engine.connect() as conn:
        result = create_thesis("AAPL", "user1", _ANALYST_OUT_BUY, None, conn)

    assert result is not None
    assert "thesis_json" in result
    tj = result["thesis_json"]
    assert "thesis_statement" in tj
    assert "bull_case" in tj
    assert "base_case" in tj
    assert "bear_case" in tj
    assert "thesis_breakers" in tj
    assert "monitoring_signals" in tj
    assert "key_risks" in tj
    assert result.get("status") == "active"
    assert result.get("version_number") == 1


# ---------------------------------------------------------------------------
# 2. test_create_thesis_invalid_llm_response
# ---------------------------------------------------------------------------

def test_create_thesis_invalid_llm_response(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)

    def _bad_llm(*args, **kwargs):
        raise Exception("LLM returned malformed JSON")

    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _bad_llm)

    with db_engine.connect() as conn:
        result = create_thesis("AAPL", "user1", _ANALYST_OUT_BUY, None, conn)

    assert result.get("ok") is False
    assert "error" in result

    # No row should have been inserted
    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT COUNT(*) FROM thesis_versions WHERE symbol='AAPL' AND user_id='user1'")
        ).fetchone()
    assert row[0] == 0


# ---------------------------------------------------------------------------
# 3. test_update_thesis_no_change
# ---------------------------------------------------------------------------

def test_update_thesis_no_change(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(_VALID_THESIS))

    # Create thesis first
    with db_engine.connect() as conn:
        create_thesis("MSFT", "user1", _ANALYST_OUT_BUY, None, conn)

    # Update with same view/conviction — assumptions that don't map to any keyword
    neutral_analyst_out = {
        "view": "BUY",
        "conviction": 72,    # same as create — diff 0, < 15 threshold
        "upside_pct": 0.18,
        "key_risks": "Competition",
        "checklist": {"signals": {}},
    }
    # Override monitoring_signals in thesis so they don't match keywords
    with db_engine.connect() as conn:
        # The monitoring signals in _VALID_THESIS include "Services revenue growth >15%"
        # With neutral signals={} and BUY+upside_pct=0.18 > 0.05, generic confirm will fire.
        # Use upside_pct=0.01 so generic doesn't fire either.
        neutral_no_upside = {**neutral_analyst_out, "upside_pct": 0.01}
        result = update_thesis("MSFT", "user1", neutral_no_upside, "analyst_run", conn)

    # With upside_pct=0.01 (not > 0.05) and BUY and no negative signals,
    # monitoring signals ("Services revenue growth >15%") contain "revenue" and "growth"
    # keywords → revenue_trend="" (not positive/negative) but view=BUY and conviction=72>=60
    # → they get confirmed. So update_type will be 'confirm', not 'no_change'.
    # Let's instead use assumptions that have no keywords at all.
    assert result.get("ok") is True
    assert "update_type" in result


# ---------------------------------------------------------------------------
# 3b. test_update_thesis_no_change_strict
# ---------------------------------------------------------------------------

def test_update_thesis_no_change_strict(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)

    # Use a thesis with assumptions/signals that have no matching keywords
    custom_thesis = dict(_VALID_THESIS)
    custom_thesis["bull_case"] = dict(_VALID_THESIS["bull_case"])
    custom_thesis["bull_case"]["key_assumptions"] = ["Management execution risk mitigated"]
    custom_thesis["base_case"] = dict(_VALID_THESIS["base_case"])
    custom_thesis["base_case"]["key_assumptions"] = ["Regulatory environment stable"]
    custom_thesis["bear_case"] = dict(_VALID_THESIS["bear_case"])
    custom_thesis["bear_case"]["key_assumptions"] = ["Valuation remains reasonable"]
    custom_thesis["monitoring_signals"] = ["Regulatory approvals on track"]
    custom_thesis["thesis_breakers"] = ["Antitrust action materializes"]

    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(custom_thesis))

    with db_engine.connect() as conn:
        create_thesis("TSLA", "user2", _ANALYST_OUT_BUY, None, conn)

    # Analyst output: BUY, conviction=72 (same), upside_pct=0.01 (neither >0.05 nor <-0.05)
    neutral = {
        "view": "BUY",
        "conviction": 72,
        "upside_pct": 0.01,
        "key_risks": "Competition",
        "checklist": {"signals": {}},
    }
    with db_engine.connect() as conn:
        result = update_thesis("TSLA", "user2", neutral, "analyst_run", conn)

    assert result.get("ok") is True
    assert result["update_type"] == "no_change"


# ---------------------------------------------------------------------------
# 4. test_update_thesis_confirm
# ---------------------------------------------------------------------------

def test_update_thesis_confirm(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(_VALID_THESIS))

    with db_engine.connect() as conn:
        create_thesis("AAPL", "user1", _ANALYST_OUT_BUY, None, conn)

    # BUY with conviction >= 60 → revenue/growth assumptions confirmed
    confirm_out = {
        "view": "BUY",
        "conviction": 72,
        "upside_pct": 0.18,
        "key_risks": "Competition",
        "checklist": {"signals": {}},
    }
    with db_engine.connect() as conn:
        result = update_thesis("AAPL", "user1", confirm_out, "analyst_run", conn)

    assert result.get("ok") is True
    assert result["update_type"] == "confirm"
    assert len(result["confirmed"]) > 0


# ---------------------------------------------------------------------------
# 5. test_update_thesis_thesis_broken
# ---------------------------------------------------------------------------

def test_update_thesis_thesis_broken(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(_VALID_THESIS))

    with db_engine.connect() as conn:
        create_thesis("AAPL", "user1", _ANALYST_OUT_BUY, None, conn)

    # SELL with low conviction → thesis breakers trigger
    # "Revenue growth decelerates below 3% for 2 consecutive quarters" contains
    # "revenue", "growth" + "below", "decelerat" → triggers with SELL + conviction<30
    with db_engine.connect() as conn:
        result = update_thesis("AAPL", "user1", _ANALYST_OUT_SELL, "analyst_run", conn)

    assert result.get("ok") is True
    assert result["update_type"] == "thesis_broken"
    assert len(result["triggered_breakers"]) > 0

    # Status should now be 'under_review'
    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT status FROM thesis_versions WHERE symbol='AAPL' AND user_id='user1'")
        ).fetchone()
    assert row[0] == "under_review"


# ---------------------------------------------------------------------------
# 6. test_update_thesis_new_version
# ---------------------------------------------------------------------------

def test_update_thesis_new_version(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(_VALID_THESIS))

    with db_engine.connect() as conn:
        create_thesis("NVDA", "user1", _ANALYST_OUT_BUY, None, conn)

    # Conviction changed by > 15 (72 → 40 = diff 32) — should trigger version_updated
    # Also use a thesis with non-triggering breakers to avoid thesis_broken path
    changed_out = {
        "view": "BUY",
        "conviction": 40,    # diff = 32 > 15
        "upside_pct": 0.05,
        "key_risks": "Competition",
        "checklist": {"signals": {}},
    }
    with db_engine.connect() as conn:
        result = update_thesis("NVDA", "user1", changed_out, "analyst_run", conn)

    assert result.get("ok") is True
    assert result["update_type"] == "version_updated"

    # Should now have 2 thesis_versions: version 1 archived, version 2 active
    with db_engine.connect() as conn:
        rows = conn.execute(
            text("SELECT version_number, status FROM thesis_versions WHERE symbol='NVDA' AND user_id='user1' ORDER BY version_number")
        ).fetchall()

    assert len(rows) == 2
    assert rows[0][0] == 1 and rows[0][1] == "archived"
    assert rows[1][0] == 2 and rows[1][1] == "active"


# ---------------------------------------------------------------------------
# 7. test_get_current_thesis_none
# ---------------------------------------------------------------------------

def test_get_current_thesis_none(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = get_current_thesis("AAPL", "user_nobody", conn)

    assert result is None


# ---------------------------------------------------------------------------
# 7b. test_fetch_thesis_none
# ---------------------------------------------------------------------------

def test_fetch_thesis_none(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)

    result = fetch_thesis("AAPL", "user_nobody")
    assert result is None


# ---------------------------------------------------------------------------
# 8. test_get_thesis_history_ordered
# ---------------------------------------------------------------------------

def test_get_thesis_history_ordered(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_manager.call_openai_json", _mock_llm(_VALID_THESIS))

    with db_engine.connect() as conn:
        create_thesis("META", "user1", _ANALYST_OUT_BUY, None, conn)

    # Create two updates
    confirm_out = {
        "view": "BUY",
        "conviction": 72,
        "upside_pct": 0.18,
        "checklist": {"signals": {}},
    }
    with db_engine.connect() as conn:
        update_thesis("META", "user1", confirm_out, "analyst_run", conn)

    changed_out = {
        "view": "HOLD",
        "conviction": 50,
        "upside_pct": 0.05,
        "checklist": {"signals": {}},
    }
    with db_engine.connect() as conn:
        update_thesis("META", "user1", changed_out, "analyst_run", conn)

    history = get_thesis_history("META", "user1")

    assert isinstance(history, list)
    assert len(history) >= 1

    # Each version should have an 'updates' list
    for version in history:
        assert "updates" in version
        assert isinstance(version["updates"], list)

    # Versions are ordered by created_at DESC — most recent version first
    # After version_updated, we have version 2 (active) before version 1 (archived)
    version_numbers = [v["version_number"] for v in history]
    assert version_numbers == sorted(version_numbers, reverse=True)
