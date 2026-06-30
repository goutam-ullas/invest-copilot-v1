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


def test_persist_cooldown_suppresses_cross_day_state_insight(db_engine, monkeypatch):
    """A still-true state insight already emitted within the cooldown window is
    NOT re-inserted on a later day. This is the NVDA forensic-flag-per-day bug:
    the flag stayed true so a fresh row was written every run, flooding the feed.
    """
    monkeypatch.setattr("app.engines.advisor_insights.get_engine", lambda: db_engine)
    from datetime import datetime, timedelta, timezone

    from app.engines.advisor_insights import _persist_insights

    uid = "u-cooldown"
    two_days_ago = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO user_advisor_insights
                    (user_id, insight_date, type, symbol, headline, urgency, dismissed)
                VALUES (:u, :d, 'forensic_flag', 'NVDA',
                        'Accounting risk flag raised for NVDA', 'high', 0)
            """),
            {"u": uid, "d": two_days_ago},
        )

    # Today's run re-emits the identical state insight.
    _persist_insights(db_engine, uid, [{
        "type": "forensic_flag",
        "symbol": "NVDA",
        "headline": "Accounting risk flag raised for NVDA",
        "detail": "still flagged",
        "urgency": "high",
    }])

    with db_engine.connect() as conn:
        n = conn.execute(
            text("SELECT COUNT(*) FROM user_advisor_insights "
                 "WHERE user_id=:u AND symbol='NVDA' AND type='forensic_flag'"),
            {"u": uid},
        ).scalar()
    assert n == 1, f"cooldown should suppress the daily re-emit; got {n} rows"


def test_persist_cooldown_allows_distinct_event(db_engine, monkeypatch):
    """A genuine event with a distinct headline still fires within the window —
    the cooldown keys on (type, symbol, headline), not (type, symbol).
    """
    monkeypatch.setattr("app.engines.advisor_insights.get_engine", lambda: db_engine)
    from datetime import datetime, timedelta, timezone

    from app.engines.advisor_insights import _persist_insights

    uid = "u-event"
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO user_advisor_insights
                    (user_id, insight_date, type, symbol, headline, urgency, dismissed)
                VALUES (:u, :d, 'big_price_move', 'NVDA', 'NVDA fell 11% today', 'high', 0)
            """),
            {"u": uid, "d": yesterday},
        )

    _persist_insights(db_engine, uid, [{
        "type": "big_price_move",
        "symbol": "NVDA",
        "headline": "NVDA rose 9% today",  # distinct headline = a new event
        "urgency": "high",
    }])

    with db_engine.connect() as conn:
        n = conn.execute(
            text("SELECT COUNT(*) FROM user_advisor_insights "
                 "WHERE user_id=:u AND type='big_price_move'"),
            {"u": uid},
        ).scalar()
    assert n == 2, f"distinct event headlines should both persist; got {n}"


# --- News-insight v2 (2026-06-30): drop misleading label/count, no raw fallback ---

def test_trim_to_sentence_no_midword_ellipsis():
    from app.engines.advisor_insights import _trim_to_sentence
    s = ("AMD is gaining share in AI accelerators and benchmarks well against "
         "Nvidia which could pressure pricing dramatically over the coming year ahead")
    out = _trim_to_sentence(s, 80)
    assert len(out) <= 81
    # ends on a sentence terminator or a clean ellipsis after a whole word
    assert out.endswith("…") or out[-1] in ".!?"
    assert not out.rstrip("…").endswith(" ")


def test_summarize_news_returns_none_without_key(monkeypatch):
    # v2: no API key → None (caller skips), never a raw fallback.
    monkeypatch.setattr("app.engines.advisor_insights.NEWS_INSIGHT_V2_ENABLED", True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    from app.engines.advisor_insights import _summarize_news_for_holding
    assert _summarize_news_for_holding("AMD", ["Some headline about NVDA"], "mixed") is None
    assert _summarize_news_for_holding("AMD", [], "mixed") is None


def test_summarize_news_legacy_fallback_when_flagged_off(monkeypatch):
    monkeypatch.setattr("app.engines.advisor_insights.NEWS_INSIGHT_V2_ENABLED", False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    from app.engines.advisor_insights import _summarize_news_for_holding
    # legacy behavior preserved: returns the raw headline rather than None
    assert _summarize_news_for_holding("AMD", ["Raw headline"], "mixed") == "Raw headline"
