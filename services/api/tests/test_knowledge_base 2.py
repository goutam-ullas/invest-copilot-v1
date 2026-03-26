# tests/test_knowledge_base.py
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.knowledge_base import (
    get_knowledge,
    format_for_context,
    upsert_knowledge,
    update_from_earnings,
    expire_stale_knowledge,
    get_knowledge_summary,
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


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_upsert_knowledge_new(db_engine, monkeypatch):
    """Inserting a new entry returns action='created' and the entry is queryable."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = upsert_knowledge(
            "AAPL", "earnings_pattern",
            "Consistently beats EPS by 3-8% through conservative guidance.",
            confidence=0.85,
            conn=conn,
        )
        conn.commit()

    assert result["ok"] is True
    assert result["action"] == "created"

    rows = get_knowledge("AAPL")
    assert len(rows) == 1
    assert rows[0]["knowledge_type"] == "earnings_pattern"
    assert "EPS" in rows[0]["content"]
    assert rows[0]["confidence"] == pytest.approx(0.85)


def test_upsert_knowledge_update_same_content(db_engine, monkeypatch):
    """Upserting a similar content updates confidence without creating a new row."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        upsert_knowledge("MSFT", "key_risk", "Cloud competition from AWS", confidence=0.6, conn=conn)
        # Similar content (substring match)
        result = upsert_knowledge("MSFT", "key_risk", "Cloud competition from AWS", confidence=0.75, conn=conn)
        conn.commit()

    assert result["ok"] is True
    assert result["action"] == "updated"

    rows = get_knowledge("MSFT", knowledge_types=["key_risk"])
    assert len(rows) == 1
    assert rows[0]["confidence"] == pytest.approx(0.75)


def test_upsert_knowledge_supersede_different_content(db_engine, monkeypatch):
    """Upserting with substantially different content supersedes old entry."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        upsert_knowledge("GOOG", "competitive_position", "Strong search monopoly dominates advertising.", confidence=0.8, conn=conn)
        result = upsert_knowledge(
            "GOOG", "competitive_position",
            "AI search from Microsoft Bing is eroding Google's market share in 2025.",
            confidence=0.7, conn=conn,
        )
        conn.commit()

    assert result["ok"] is True
    assert result["action"] == "superseded"

    # Only one active entry
    rows = get_knowledge("GOOG", knowledge_types=["competitive_position"])
    assert len(rows) == 1
    assert "Bing" in rows[0]["content"]

    # Superseded entry still in DB but not returned
    with db_engine.connect() as conn:
        all_rows = conn.execute(
            text("SELECT COUNT(*) FROM company_knowledge WHERE symbol='GOOG'")
        ).fetchone()
    assert all_rows[0] == 2


def test_get_knowledge_filters_superseded(db_engine, monkeypatch):
    """Superseded entries are not returned by get_knowledge."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Insert directly with superseded=1
        conn.execute(text("""
            INSERT INTO company_knowledge
              (symbol, knowledge_type, content, confidence, superseded, created_at, updated_at)
            VALUES ('TSLA', 'key_risk', 'Old risk entry', 0.5, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """))
        conn.commit()

    rows = get_knowledge("TSLA")
    assert rows == []


def test_get_knowledge_filters_expired(db_engine, monkeypatch):
    """Entries with valid_until in the past are not returned."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO company_knowledge
              (symbol, knowledge_type, content, confidence, valid_until, superseded,
               created_at, updated_at)
            VALUES ('NVDA', 'industry_dynamic', 'GPU shortage drove 2022 margins.', 0.7,
                    '2023-01-01', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """))
        conn.commit()

    rows = get_knowledge("NVDA")
    assert rows == []


def test_format_for_context_empty():
    """Empty list returns empty string."""
    result = format_for_context([])
    assert result == ""


def test_format_for_context_multiple_types(db_engine, monkeypatch):
    """Entries of 2 types produce both section headers in output."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        upsert_knowledge("AMZN", "earnings_pattern", "Beats Q4 consistently on Prime revenue.", confidence=0.8, conn=conn)
        upsert_knowledge("AMZN", "key_risk", "AWS margin compression from capex.", confidence=0.7, conn=conn)
        conn.commit()

    rows = get_knowledge("AMZN")
    output = format_for_context(rows)

    assert "=== Company Knowledge ===" in output
    assert "Earnings Pattern" in output
    assert "Key Risk" in output
    assert "Prime revenue" in output
    assert "capex" in output


def test_update_from_earnings_writes_guidance_accuracy(db_engine, monkeypatch):
    """process_earnings_actuals via update_from_earnings writes a guidance_accuracy entry."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.knowledge_base.KNOWLEDGE_BASE_LLM_UPDATES", False)

    # Need earnings_events table — created by migration 0032
    review_json = {
        "actual_eps": 1.50,
        "estimated_eps": 1.20,
        "eps_beat_miss": "beat",
        "eps_surprise_pct": 25.0,   # 25% — well above 5% threshold
        "guidance_delta": "raised",
        "period": "Q3-2025",
    }

    with db_engine.connect() as conn:
        result = update_from_earnings("AAPL", review_json, conn)
        conn.commit()

    assert result["ok"] is True
    assert result["entries_written"] >= 1

    rows = get_knowledge("AAPL", knowledge_types=["guidance_accuracy"])
    assert len(rows) == 1
    assert "beat" in rows[0]["content"]
    assert rows[0]["confidence"] == pytest.approx(0.95)


def test_update_from_earnings_small_surprise_skips(db_engine, monkeypatch):
    """Small surprise (< 5%) does not write a guidance_accuracy entry."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.knowledge_base.KNOWLEDGE_BASE_LLM_UPDATES", False)

    review_json = {
        "actual_eps": 1.01,
        "estimated_eps": 1.00,
        "eps_surprise_pct": 1.0,  # 1% — below 5% threshold, no entry written
        "guidance_delta": "maintained",
        "period": "Q2-2025",
    }

    with db_engine.connect() as conn:
        result = update_from_earnings("META", review_json, conn)
        conn.commit()

    assert result["ok"] is True
    assert result["entries_written"] == 0


def test_get_knowledge_summary_counts(db_engine, monkeypatch):
    """3 entries across 2 types for a symbol → summary reflects correct counts."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Insert 2 different key_risk entries — second will supersede first
        upsert_knowledge("CRM", "key_risk", "Salesforce faces macro headwinds in enterprise IT spend.", confidence=0.6, conn=conn)
        upsert_knowledge("CRM", "key_risk", "Competition from Microsoft Dynamics gaining enterprise share.", confidence=0.65, conn=conn)
        upsert_knowledge("CRM", "mgmt_track_record", "Benioff has met or exceeded guidance for 8 consecutive quarters.", confidence=0.85, conn=conn)
        conn.commit()

    summary = get_knowledge_summary("CRM")
    assert summary["symbol"] == "CRM"
    # Only 2 active: one key_risk (latest after supersede), one mgmt_track_record
    assert summary["total_active"] == 2
    assert summary["by_type"].get("mgmt_track_record") == 1
    assert summary["by_type"].get("key_risk") == 1
    assert summary["last_updated"] is not None


def test_knowledge_disabled(db_engine, monkeypatch):
    """With KNOWLEDGE_BASE_ENABLED=False, get_knowledge returns [] gracefully."""
    monkeypatch.setattr("app.engines.knowledge_base.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.knowledge_base.KNOWLEDGE_BASE_ENABLED", False)

    # Seed a real entry
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO company_knowledge
              (symbol, knowledge_type, content, confidence, superseded, created_at, updated_at)
            VALUES ('IBM', 'earnings_pattern', 'Some pattern', 0.7, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """))
        conn.commit()

    rows = get_knowledge("IBM")
    assert rows == []
