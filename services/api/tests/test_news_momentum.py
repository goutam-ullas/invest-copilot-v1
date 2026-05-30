"""Phase 4 — news_momentum.get_news_momentum (news-flow signal)."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.news_momentum as nm


@pytest.fixture
def eng(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=engine)
    return engine


def _seed(conn, *, aid, sym, days_ago, severity, headline="H",
          sentiment=None, relevance="direct", material=1):
    pub = (date.today() - timedelta(days=days_ago)).isoformat()
    meta = json.dumps({"insights": [{"ticker": sym, "sentiment": sentiment}]}) if sentiment else None
    conn.execute(text("""
        INSERT INTO news_articles_raw
          (id, url_hash, url, source, headline, published_at,
           related_symbols_hint, polygon_metadata, classification_status)
        VALUES (:id,:h,:u,'polygon:Reuters',:hd,:p,:sym,:meta,'classified')
    """), {"id": aid, "h": f"h{aid}", "u": f"http://x/{aid}", "hd": headline,
           "p": pub, "sym": sym, "meta": meta})
    conn.execute(text("""
        INSERT INTO news_events (article_id, is_material, event_type, severity)
        VALUES (:id, :m, 'regulatory_action', :sev)
    """), {"id": aid, "m": material, "sev": severity})
    conn.execute(text("""
        INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
        VALUES (:id, :sym, :rel)
    """), {"id": aid, "sym": sym, "rel": relevance})


def test_accelerating_negative_flow(eng):
    with eng.connect() as c:
        # cluster of 5 recent (last 30d), only 1 older (31-90d) → accelerating
        for i in range(5):
            _seed(c, aid=i + 1, sym="AAPL", days_ago=3 + i, severity="high",
                  sentiment="negative", headline=f"probe {i}")
        _seed(c, aid=99, sym="AAPL", days_ago=80, severity="medium", sentiment="negative")
        c.commit()
        m = nm.get_news_momentum("AAPL", c)

    assert m is not None
    assert m["windows"][30]["n"] == 5
    assert m["windows"][90]["n"] == 6
    assert m["trend"] == "accelerating"
    assert m["net_sentiment_pct"] == -100.0           # all negative
    assert len(m["notable"]) >= 1 and m["notable"][0]["severity"] == "high"


def test_none_when_empty(eng):
    with eng.connect() as c:
        m = nm.get_news_momentum("ZZZZ", c)
    assert m is None


def test_own_connection_path(eng, monkeypatch):
    monkeypatch.setattr(nm, "get_engine", lambda: eng)
    with eng.connect() as c:
        _seed(c, aid=1, sym="AAPL", days_ago=5, severity="severe", sentiment="positive")
        _seed(c, aid=2, sym="AAPL", days_ago=8, severity="high", sentiment="positive")
        c.commit()
    m = nm.get_news_momentum("AAPL")            # conn=None → opens its own
    assert m is not None and m["net_sentiment_pct"] == 100.0
