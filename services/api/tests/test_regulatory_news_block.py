from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import news_summarizer


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    today = datetime.now(timezone.utc).date().isoformat()
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO news_articles_raw (url_hash, url, source, headline, published_at, related_symbols_hint, classification_status) "
            "VALUES ('h1','https://reuters.com/x','Reuters','US tightens AI-chip export controls to China',:d,'NVDA','classified')"
        ), {"d": today})
        aid = c.execute(text("SELECT id FROM news_articles_raw WHERE url_hash='h1'")).scalar()
        c.execute(text(
            "INSERT INTO news_events (article_id, is_material, event_type, severity, affected_symbols, rationale, classified_at) "
            "VALUES (:aid, 1, 'regulatory_action', 'high', 'NVDA', 'export controls', :d)"
        ), {"aid": aid, "d": today})
    monkeypatch.setattr(news_summarizer, "get_engine", lambda: eng)
    return eng


def test_regulatory_block_surfaces_event_with_link(db):
    out = news_summarizer.render_regulatory_news_block("NVDA")
    assert "### REGULATORY & POLICY" in out
    assert "export controls" in out.lower()
    assert "https://reuters.com/x" in out  # real article link is included
    assert "regulatory action" in out.lower()


def test_regulatory_block_empty_for_unrelated_symbol(db):
    assert news_summarizer.render_regulatory_news_block("KO") == ""
