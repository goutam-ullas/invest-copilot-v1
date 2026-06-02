# tests/test_symbol_events.py
"""Tests for the symbol_events engine (price-chart annotation source)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import symbol_events
from app.engines.symbol_events import fetch_symbol_events


def _create_company_docs(conn) -> None:
    """company_docs is created at runtime (pgvector) outside migrations —
    create a minimal SQLite stand-in carrying the columns the engine reads."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS company_docs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol       TEXT NOT NULL,
            doc_type     TEXT,
            section      TEXT,
            title        TEXT,
            published_at TEXT
        )
    """))
    conn.commit()


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _create_company_docs(conn)
    return eng


def _seed(conn) -> None:
    # earnings_actuals — a beat.
    conn.execute(text("""
        INSERT INTO earnings_actuals (symbol, period_end, actual_eps, estimated_eps,
                                      surprise_pct, surprise_dir, reported_at, source)
        VALUES ('AAPL', '2026-03-31', 2.18, 2.10, 3.8, 'beat', '2026-04-15', 'finnhub')
    """))
    # estimate_revisions — a downward revision.
    conn.execute(text("""
        INSERT INTO estimate_revisions (symbol, period_end, revision_date,
                                        eps_est_before, eps_est_after, revision_pct, direction)
        VALUES ('AAPL', '2026-09-30', '2026-04-20', 6.50, 6.20, -4.6, 'down')
    """))
    # sell_side_ratings — two snapshots so the target raise (+10%) is the event.
    conn.execute(text("""
        INSERT INTO sell_side_ratings (symbol, region, target_mean, run_ts, source)
        VALUES ('AAPL', 'us', 200.0, '2026-02-01', 'finnhub')
    """))
    conn.execute(text("""
        INSERT INTO sell_side_ratings (symbol, region, target_mean, run_ts, source)
        VALUES ('AAPL', 'us', 220.0, '2026-04-10', 'finnhub')
    """))
    # company_docs — a 10-Q filing (and a narrative section that must NOT surface).
    conn.execute(text("""
        INSERT INTO company_docs (symbol, doc_type, section, title, published_at)
        VALUES ('AAPL', '10-Q', NULL, 'Form 10-Q Q2 2026', '2026-05-02')
    """))
    conn.execute(text("""
        INSERT INTO company_docs (symbol, doc_type, section, title, published_at)
        VALUES ('AAPL', 'risk_factors', 'item_1a', 'Risk Factors', '2026-05-02')
    """))
    # news — one material product-launch (news) + one regulatory (FDA).
    conn.execute(text("""
        INSERT INTO news_articles_raw (id, url_hash, url, source, headline, published_at)
        VALUES (1, 'h1', 'http://x/1', 'Reuters', 'Apple unveils new product line', '2026-04-25')
    """))
    conn.execute(text("""
        INSERT INTO news_articles_raw (id, url_hash, url, source, headline, published_at)
        VALUES (2, 'h2', 'http://x/2', 'BioPharma', 'FDA assigns PDUFA target date', '2026-05-10')
    """))
    conn.execute(text("""
        INSERT INTO news_events (article_id, is_material, event_type, severity)
        VALUES (1, 1, 'product_launch', 'high')
    """))
    conn.execute(text("""
        INSERT INTO news_events (article_id, is_material, event_type, severity)
        VALUES (2, 1, 'pdufa_target_date_assigned', 'critical')
    """))
    conn.execute(text("INSERT INTO news_event_symbol_link (article_id, symbol, relevance) VALUES (1, 'AAPL', 'direct')"))
    conn.execute(text("INSERT INTO news_event_symbol_link (article_id, symbol, relevance) VALUES (2, 'AAPL', 'direct')"))
    conn.commit()


def _news_article(conn, aid, headline, relevance):
    conn.execute(text(
        "INSERT INTO news_articles_raw (id, url_hash, url, source, headline, published_at) "
        "VALUES (:i, :h, :u, 'Reuters', :hl, '2026-05-01')"
    ), {"i": aid, "h": f"h{aid}", "u": f"http://x/{aid}", "hl": headline})
    conn.execute(text(
        "INSERT INTO news_events (article_id, is_material, event_type, severity) "
        "VALUES (:i, 1, 'general', 'high')"
    ), {"i": aid})
    conn.execute(text(
        "INSERT INTO news_event_symbol_link (article_id, symbol, relevance) VALUES (:i, 'AAPL', :r)"
    ), {"i": aid, "r": relevance})


def test_news_relevance_filters_non_direct(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_events.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed(conn)
        _news_article(conn, 30, "Sector roundup: tech stocks rally broadly", "sector_wide")
        conn.commit()
    titles = [e["title"] for e in fetch_symbol_events("AAPL")["events"]]
    assert not any("Sector roundup" in t for t in titles), titles
    assert any("Apple unveils" in t for t in titles)


def test_news_requires_company_name_when_available(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_events.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS universe_us (symbol TEXT, name TEXT)"))
        conn.execute(text("INSERT INTO universe_us (symbol, name) VALUES ('AAPL', 'Apple Inc. - Common Stock')"))
        _news_article(conn, 40, "Apple cuts iPhone prices ahead of festival", "direct")
        _news_article(conn, 41, "Why are Intel shares soaring today", "direct")
        conn.commit()
    titles = [e["title"] for e in fetch_symbol_events("AAPL")["events"]]
    assert any("Apple cuts" in t for t in titles), titles
    assert not any("Intel" in t for t in titles), titles


def test_empty_symbol_returns_ok(db_engine, monkeypatch):
    monkeypatch.setattr(symbol_events, "get_engine", lambda: db_engine)
    res = fetch_symbol_events("AAPL", lookback_days=1850)
    assert res["ok"] is True
    assert res["count"] == 0
    assert res["events"] == []


def test_feature_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(symbol_events, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_events, "SYMBOL_EVENTS_ENABLED", False)
    res = fetch_symbol_events("AAPL", lookback_days=1850)
    assert res["ok"] is True
    assert res.get("skipped") is True
    assert res["events"] == []


def test_aggregates_all_sources(db_engine, monkeypatch):
    monkeypatch.setattr(symbol_events, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed(conn)

    res = fetch_symbol_events("AAPL", region="us", lookback_days=1850, window="all")
    assert res["ok"] is True
    events = res["events"]
    assert res["count"] == len(events)

    # Sorted ascending by date.
    dates = [e["date"] for e in events]
    assert dates == sorted(dates)

    by_type: dict[str, list[dict]] = {}
    for e in events:
        by_type.setdefault(e["type"], []).append(e)

    # Each source surfaced with the right type + impact direction.
    assert len(by_type["earnings"]) == 1
    assert by_type["earnings"][0]["impact_direction"] == "up"
    assert by_type["earnings"][0]["date"] == "2026-04-15"

    assert len(by_type["rating"]) == 2  # estimate revision (down) + PT raise (up)
    impacts = {e["impact_direction"] for e in by_type["rating"]}
    assert impacts == {"up", "down"}

    assert len(by_type["filing"]) == 1  # only the 10-Q, not the risk_factors section
    assert by_type["filing"][0]["title"] == "Quarterly financial report"
    assert by_type["filing"][0]["impact_direction"] == "neutral"

    assert len(by_type["news"]) == 1
    assert by_type["news"][0]["impact_direction"] == "unknown"

    assert len(by_type["regulatory"]) == 1
    assert "regulatory" in by_type["regulatory"][0]["description"].lower()
    assert "pdufa" in by_type["regulatory"][0]["title"].lower()  # headline preserved

    # Every event carries the required keys.
    for e in events:
        assert set(e) >= {"date", "type", "title", "impact_direction", "source"}


def test_window_excludes_old_events(db_engine, monkeypatch):
    monkeypatch.setattr(symbol_events, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # A filing well outside a 35-day lookback window.
        conn.execute(text("""
            INSERT INTO company_docs (symbol, doc_type, title, published_at)
            VALUES ('AAPL', '8-K', '8-K', '2020-01-15')
        """))
        conn.commit()
    res = fetch_symbol_events("AAPL", lookback_days=35)
    assert res["ok"] is True
    assert res["count"] == 0


def test_headline_direction_classifies_clear_price_moves():
    """Headline sentiment feeds impact_direction so the chart's directional gate
    can reject a clickbait headline that contradicts the move."""
    from app.engines.symbol_events import _headline_direction as h
    assert h("Why Reddit (RDDT) Stock Is Nosediving") == "down"
    assert h("Why Reddit Stock Tumbled This Week") == "down"
    assert h("Why Reddit Stock Soared 40% in August") == "up"
    assert h("Reddit (RDDT) Q2 Revenue Jumps 78%") == "up"
    # Ambiguous / non-price headlines stay 'unknown' (no false positives) so
    # the gate falls back to the price-reaction sign.
    assert h("Reddit launches a new ad product") == "unknown"
    assert h("Reddit drops a new feature for moderators") == "unknown"
    assert h("") == "unknown"


def test_price_recap_headlines_flagged():
    """Headlines that merely narrate the stock's own move ('Shares Rally…',
    'Why <X> Stock…') must be flagged so the chart bars them from EXPLAINING a
    move — attributing '+9.6% to [the stock rallied]' is circular. Headlines
    whose subject is something other than the share price (revenue, a product,
    an upgrade) are real catalysts and must NOT be flagged."""
    from app.engines.symbol_events import _is_price_recap as r
    # price-recaps → flagged
    assert r("Lululemon Shares Rally After Hours as CEO Plans Exit") is True
    assert r("Why Reddit Stock Is Nosediving") is True
    assert r("Why Reddit Stock Soared 40% in August") is True
    assert r("Lululemon Stock Tumbles on Weak Guidance") is True
    assert r("AMD shares jump after earnings beat") is True
    assert r("Tesla shares sink 8% premarket") is True
    # real catalysts (subject ≠ share price) → not flagged
    assert r("Lululemon Q2 Revenue Jumps 78%, Raises Guidance") is False
    assert r("FDA approves new Pfizer drug for rare disease") is False
    assert r("Morgan Stanley upgrades Nvidia to Overweight") is False
    assert r("CEO of lululemon to step down next year") is False
    assert r("") is False
