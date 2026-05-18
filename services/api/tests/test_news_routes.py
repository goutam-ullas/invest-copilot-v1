"""Smoke tests for news event routes."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_events(eng):
    """Seed a handful of news_articles_raw + news_events + symbol_link rows."""
    rows = [
        # (article_id, headline, source, severity, event_type, affected, industries, horizon)
        (1, "Trump announces 25% tariffs on EU autos",        "yahoo",   "severe", "regulatory_action", "VOW3.DE,BMW.DE,MBG.DE",      "Automobiles", 180),
        (2, "Iran strike on Saudi oil facility",              "gdelt",   "severe", "geopolitical",      "XOM,CVX,APA",                "Energy",      90),
        (3, "ECB signals dovish pivot in March meeting",      "polygon", "high",   "macro_pivot",       "ASML.AS,SAP.DE",             "Technology",  60),
        (4, "Routine product launch (filler)",                "pr",      "low",    "product_launch",    "AAPL",                       "Technology",  30),
        (5, "AAPL hit by China tariff",                       "yahoo",   "high",   "regulatory_action", "AAPL,QCOM",                  "Technology",  120),
    ]
    with eng.connect() as conn:
        for art_id, headline, src, sev, ev_type, affected, industries, horizon in rows:
            conn.execute(
                text("""
                    INSERT INTO news_articles_raw
                        (id, url_hash, url, source, headline, published_at, classification_status)
                    VALUES (:id, :uh, :u, :s, :h, :p, 'classified')
                """),
                {
                    "id": art_id,
                    "uh": f"hash_{art_id}",
                    "u": f"https://example.com/{art_id}",
                    "s": src,
                    "h": headline,
                    "p": "2026-05-18T10:00:00Z",
                },
            )
            conn.execute(
                text("""
                    INSERT INTO news_events
                        (article_id, is_material, event_type, severity, affected_symbols,
                         industries_touched, rationale, horizon_impact_days, classified_at)
                    VALUES (:aid, 1, :etype, :sev, :aff, :ind, 'seed', :horizon, CURRENT_TIMESTAMP)
                """),
                {
                    "aid": art_id,
                    "etype": ev_type,
                    "sev": sev,
                    "aff": affected,
                    "ind": industries,
                    "horizon": horizon,
                },
            )
            for sym in affected.split(","):
                conn.execute(
                    text("""
                        INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
                        VALUES (:aid, :sym, 'direct')
                    """),
                    {"aid": art_id, "sym": sym.strip().upper()},
                )
        conn.commit()


def test_macro_stream_filters_to_macro_event_types(db_engine, monkeypatch):
    from app.routes import news as news_module
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(news_module, "get_engine", lambda: db_engine)
    _seed_events(db_engine)

    result = news_module.macro_stream(
        hours=720, severity_min="high", limit=20, region="US", user_id="test"
    )
    types_returned = {e["event_type"] for e in result["events"]}
    assert types_returned.issubset({"macro_pivot", "geopolitical", "regulatory_action"})
    # Product launch (article_id=4) should NOT appear.
    assert 4 not in {e["article_id"] for e in result["events"]}
    # Tariff event (severe) should be first by severity ordering.
    assert result["events"][0]["severity"] == "severe"


def test_macro_stream_excludes_low_severity(db_engine, monkeypatch):
    from app.routes import news as news_module
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(news_module, "get_engine", lambda: db_engine)
    _seed_events(db_engine)

    result = news_module.macro_stream(
        hours=720, severity_min="high", limit=20, region="US", user_id="test"
    )
    severities = {e["severity"] for e in result["events"]}
    assert "low" not in severities
    assert "medium" not in severities


def test_symbol_events_filters_to_symbol(db_engine, monkeypatch):
    from app.routes import news as news_module
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(news_module, "get_engine", lambda: db_engine)
    _seed_events(db_engine)

    result = news_module.symbol_events(
        symbol="AAPL", hours=720, severity_min="medium", limit=20, user_id="test"
    )
    assert result["symbol"] == "AAPL"
    # Two events touch AAPL: article 4 (low/product_launch) and 5 (high/regulatory_action).
    # Low excluded by severity_min='medium'.
    article_ids = {e["article_id"] for e in result["events"]}
    assert 5 in article_ids
    assert 4 not in article_ids


def test_symbol_events_includes_relevance(db_engine, monkeypatch):
    from app.routes import news as news_module
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(news_module, "get_engine", lambda: db_engine)
    _seed_events(db_engine)

    result = news_module.symbol_events(
        symbol="AAPL", hours=720, severity_min="medium", limit=20, user_id="test"
    )
    assert all(e["relevance"] == "direct" for e in result["events"])


def test_empty_when_no_events(db_engine, monkeypatch):
    from app.routes import news as news_module
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(news_module, "get_engine", lambda: db_engine)
    # No seed.
    result = news_module.macro_stream(hours=72, severity_min="high", limit=20, region="US", user_id="test")
    assert result["events"] == []
