"""Phase 3 — forward-dated news events surfaced as catalysts in get_upcoming_catalysts."""
from __future__ import annotations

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


def _seed_news_event(conn, *, aid, sym, published_at, horizon, event_type,
                     relevance="direct", material=1):
    conn.execute(text("""
        INSERT INTO news_articles_raw
          (id, url_hash, url, source, headline, published_at,
           related_symbols_hint, classification_status)
        VALUES (:id,:h,:u,'polygon:Reuters','H',:p,:sym,'classified')
    """), {"id": aid, "h": f"h{aid}", "u": f"http://x/{aid}", "p": published_at, "sym": sym})
    conn.execute(text("""
        INSERT INTO news_events (article_id, is_material, event_type, severity,
                                 horizon_impact_days, rationale)
        VALUES (:id, :m, :et, 'high', :hz, 'FDA decision expected')
    """), {"id": aid, "m": material, "et": event_type, "hz": horizon})
    conn.execute(text("""
        INSERT INTO news_event_symbol_link (article_id, symbol, relevance)
        VALUES (:id, :sym, :rel)
    """), {"id": aid, "sym": sym, "rel": relevance})


def test_future_news_event_becomes_catalyst(eng, monkeypatch):
    monkeypatch.setattr(qb, "CATALYSTS_FROM_NEWS_ENABLED", True)
    today = date.today()
    with eng.connect() as c:
        # future: published 10d ago, 40d horizon → implied today+30
        _seed_news_event(c, aid=1, sym="PFE",
                         published_at=(today - timedelta(days=10)).isoformat(),
                         horizon=40, event_type="pdufa_target_date_assigned")
        # stale source (outside 180d window) → excluded
        _seed_news_event(c, aid=2, sym="PFE",
                         published_at=(today - timedelta(days=200)).isoformat(),
                         horizon=230, event_type="product_launch")
        # past implied date → excluded
        _seed_news_event(c, aid=3, sym="PFE",
                         published_at=(today - timedelta(days=100)).isoformat(),
                         horizon=10, event_type="regulatory_action")
        # adjacent relevance → excluded
        _seed_news_event(c, aid=4, sym="PFE",
                         published_at=(today - timedelta(days=5)).isoformat(),
                         horizon=60, event_type="product_launch", relevance="adjacent")
        c.commit()
        out = qb.get_upcoming_catalysts("PFE", c)

    news_cats = [x for x in out if x.get("source") == "news"]
    assert len(news_cats) == 1
    cat = news_cats[0]
    assert cat["days_out"] in (29, 30, 31)          # ~today+30, tolerate run-date
    assert "pdufa" in cat["type"] or "FDA" in cat["description"]


def test_flag_off_suppresses_news_catalysts(eng, monkeypatch):
    monkeypatch.setattr(qb, "CATALYSTS_FROM_NEWS_ENABLED", False)
    today = date.today()
    with eng.connect() as c:
        _seed_news_event(c, aid=1, sym="PFE",
                         published_at=(today - timedelta(days=10)).isoformat(),
                         horizon=40, event_type="pdufa_target_date_assigned")
        c.commit()
        out = qb.get_upcoming_catalysts("PFE", c)
    assert all(x.get("source") != "news" for x in out)
