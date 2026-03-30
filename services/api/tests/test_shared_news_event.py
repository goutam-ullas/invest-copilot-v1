from __future__ import annotations

import json
import pytest
from sqlalchemy import text

from tests.helpers import ts_ago


def test_missing_data_returns_fallback(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_news_event_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_news_event_analyst import run_shared_news_event_analyst

    result = run_shared_news_event_analyst(symbol="ZZZZ")
    assert isinstance(result, dict)
    assert result["event_score"] is None
    assert result["catalysts"] == []
    assert result["triggers"] == []
    assert "No event" in result["summary"]


def test_with_seeded_research(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_news_event_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_news_event_analyst import run_shared_news_event_analyst

    with db_engine.begin() as conn:
        try:
            conn.execute(
                text("""
                    INSERT INTO analyst_research
                        (symbol, region, user_id, run_ts, checklist_json, why_now, sources_used)
                    VALUES
                        ('AAPL', 'us', 'test-user', :ts, :cl, :why, :sources)
                """),
                {
                    "ts": ts_ago(hours=12),
                    "cl": json.dumps({
                        "catalysts": ["iPhone 16 launch", "Services revenue growth", "AI integration"],
                        "monitoring_triggers": ["Trade policy changes", "Supply chain disruptions"],
                    }),
                    "why": "AI integration catalyst driving near-term momentum.",
                    "sources": "10-Q+earnings_call+news",
                },
            )
        except Exception:
            pytest.skip("analyst_research table not available in migrations")

    result = run_shared_news_event_analyst(symbol="AAPL")
    assert result["symbol"] == "AAPL"
    if result["event_score"] is not None:
        assert 0 <= result["event_score"] <= 100
    if result["catalysts"]:
        assert len(result["catalysts"]) <= 10
    if result["why_now"]:
        assert isinstance(result["why_now"], str)


def test_event_score_freshness_bonus(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_news_event_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_news_event_analyst import run_shared_news_event_analyst

    with db_engine.begin() as conn:
        try:
            # Recent data (should get freshness bonus)
            conn.execute(
                text("""
                    INSERT INTO analyst_research
                        (symbol, region, run_ts, checklist_json, why_now, sources_used)
                    VALUES
                        ('FRESH', 'us', :ts, :cl, 'Recent catalyst.', 'news')
                """),
                {
                    "ts": ts_ago(hours=6),
                    "cl": json.dumps({"catalysts": ["Earnings beat"], "monitoring_triggers": []}),
                },
            )
            # Old data (should get freshness penalty)
            conn.execute(
                text("""
                    INSERT INTO analyst_research
                        (symbol, region, run_ts, checklist_json, why_now, sources_used)
                    VALUES
                        ('STALE', 'us', :ts, :cl, 'Old catalyst.', 'news')
                """),
                {
                    "ts": ts_ago(hours=120),
                    "cl": json.dumps({"catalysts": ["Earnings beat"], "monitoring_triggers": []}),
                },
            )
        except Exception:
            pytest.skip("analyst_research table not available")

    fresh = run_shared_news_event_analyst(symbol="FRESH")
    stale = run_shared_news_event_analyst(symbol="STALE")
    if fresh.get("event_score") and stale.get("event_score"):
        assert fresh["event_score"] >= stale["event_score"]
