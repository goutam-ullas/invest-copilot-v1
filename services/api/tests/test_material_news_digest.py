"""Phase 2 — get_material_news_digest (material-news briefing evidence)."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.quant_briefing as qb


@pytest.fixture
def eng(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=engine)
    return engine


def _seed(conn, *, aid, sym, days_ago, event_type, severity, headline,
          sentiment=None, relevance="direct", material=1):
    pub = (date.today() - timedelta(days=days_ago)).isoformat()
    meta = None
    if sentiment:
        meta = json.dumps({"insights": [{"ticker": sym, "sentiment": sentiment}]})
    conn.execute(text("""
        INSERT INTO news_articles_raw
          (id, url_hash, url, source, headline, published_at,
           related_symbols_hint, polygon_metadata, classification_status)
        VALUES (:id,:h,:u,'polygon:Reuters',:hd,:p,:sym,:meta,'classified')
    """), {"id": aid, "h": f"h{aid}", "u": f"http://x/{aid}", "hd": headline,
           "p": pub, "sym": sym, "meta": meta})
    conn.execute(text("""
        INSERT INTO news_events (article_id, is_material, event_type, severity, rationale)
        VALUES (:id, :m, :et, :sev, 'r')
    """), {"id": aid, "m": material, "et": event_type, "sev": severity})
    conn.execute(text("""
        INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
        VALUES (:id, :sym, :rel)
    """), {"id": aid, "sym": sym, "rel": relevance})


def test_digest_groups_and_scores_sentiment(eng):
    with eng.connect() as c:
        _seed(c, aid=1, sym="AAPL", days_ago=5, event_type="regulatory_action",
              severity="high", headline="EU opens probe", sentiment="negative")
        _seed(c, aid=2, sym="AAPL", days_ago=10, event_type="regulatory_action",
              severity="severe", headline="DOJ suit filed", sentiment="negative")
        _seed(c, aid=3, sym="AAPL", days_ago=15, event_type="product_launch",
              severity="medium", headline="New chip unveiled", sentiment="positive")
        # excluded: low severity, adjacent relevance, stale
        _seed(c, aid=4, sym="AAPL", days_ago=2, event_type="other",
              severity="low", headline="minor note")
        _seed(c, aid=5, sym="AAPL", days_ago=1, event_type="m_and_a",
              severity="high", headline="adjacent", relevance="adjacent")
        _seed(c, aid=6, sym="AAPL", days_ago=200, event_type="litigation",
              severity="high", headline="old suit")
        c.commit()
        dig = qb.get_material_news_digest("AAPL", c)

    assert dig is not None
    assert dig["n"] == 3                                   # only the 3 qualifying
    assert dig["dominant_narrative"] == "regulatory_action"
    assert dig["sentiment_counts"] == {"positive": 1, "neutral": 0, "negative": 2}
    # severe ranks first
    assert dig["items"][0]["severity"] == "severe"


def test_digest_none_when_no_material(eng):
    with eng.connect() as c:
        _seed(c, aid=1, sym="AAPL", days_ago=5, event_type="other",
              severity="low", headline="nothing")
        c.commit()
        dig = qb.get_material_news_digest("AAPL", c)
    assert dig is None
