from __future__ import annotations

import pytest
from sqlalchemy import text


def test_disabled_returns_skipped(monkeypatch):
    monkeypatch.setattr("app.engines.advisor_insights.ADVISOR_PROACTIVE_INSIGHTS_ENABLED", False)
    from app.engines.advisor_insights import generate_proactive_insights

    result = generate_proactive_insights(user_id="test")
    assert result["ok"] is True
    assert result["skipped"] is True


def test_generate_returns_ok(db_engine, monkeypatch):
    """With empty DB, generate_proactive_insights should succeed (no insights to build)."""
    monkeypatch.setattr("app.engines.advisor_insights.ADVISOR_PROACTIVE_INSIGHTS_ENABLED", True)
    monkeypatch.setattr("app.engines.advisor_insights.get_engine", lambda: db_engine)
    from app.engines.advisor_insights import generate_proactive_insights

    result = generate_proactive_insights(user_id="test")
    assert result["ok"] is True
    assert isinstance(result.get("count"), int)


def test_fetch_todays_insights_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.advisor_insights.get_engine", lambda: db_engine)
    from app.engines.advisor_insights import fetch_todays_insights

    result = fetch_todays_insights(user_id="test")
    assert isinstance(result, list)


def test_fetch_todays_insights_with_seeded_row(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.advisor_insights.get_engine", lambda: db_engine)
    from app.engines.advisor_insights import fetch_todays_insights
    from datetime import datetime, timezone

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO user_advisor_insights
                    (user_id, insight_date, type, symbol, headline, detail, urgency, dismissed)
                VALUES
                    (:uid, :d, 'earnings_upcoming', 'AAPL', 'AAPL earnings in 2 days',
                     'Report expected Thursday.', 'high', 0)
            """),
            {"uid": "test", "d": today},
        )

    result = fetch_todays_insights(user_id="test")
    assert isinstance(result, list)
    assert len(result) >= 1
    assert result[0]["symbol"] == "AAPL"
    assert result[0]["type"] == "earnings_upcoming"


def test_build_insights_structure(db_engine, monkeypatch):
    """_build_insights returns a list (may be empty with no data)."""
    monkeypatch.setattr("app.engines.advisor_insights.get_engine", lambda: db_engine)
    from app.engines.advisor_insights import _build_insights

    insights = _build_insights(db_engine, user_id="test")
    assert isinstance(insights, list)
    assert len(insights) <= 5
    for ins in insights:
        assert "type" in ins
        assert "headline" in ins
