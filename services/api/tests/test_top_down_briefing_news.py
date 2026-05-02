# services/api/tests/test_top_down_briefing_news.py
"""Phase D — top_down_briefing news_monitor subsection tests.

Covers the new "RECENT MATERIAL EVENTS (last 72h)" subsection that surfaces
news_events + news_event_symbol_link + news_articles_raw rows inside the
top-down briefing the Lead Analyst reads. Mirrors the SQLite fixture
pattern from `test_top_down_briefing.py` and the news event seeding
helpers from `test_reanalysis_triggers_news.py`.
"""
from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    with e.connect() as conn:
        # Stub analyst_research so migration 0120a's ALTER works.
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                run_ts TEXT,
                user_id TEXT
            )
        """))
        conn.commit()
    run_migrations(engine=e)
    return e


def _reload_tdb(
    monkeypatch,
    *,
    top_down_enabled: bool = True,
    news_enabled: bool = True,
    eng=None,
    lookback_hours: int = 72,
    max_events: int = 5,
):
    monkeypatch.setenv("TOP_DOWN_BRIEFING_ENABLED", "1" if top_down_enabled else "0")
    monkeypatch.setenv("NEWS_MONITOR_BRIEFING_ENABLED", "1" if news_enabled else "0")
    monkeypatch.setenv("NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS", str(lookback_hours))
    monkeypatch.setenv("NEWS_MONITOR_BRIEFING_MAX_EVENTS", str(max_events))
    import app.engines.top_down_briefing as tdb
    importlib.reload(tdb)
    monkeypatch.setattr(tdb, "TOP_DOWN_BRIEFING_ENABLED", top_down_enabled)
    monkeypatch.setattr(tdb, "NEWS_MONITOR_BRIEFING_ENABLED", news_enabled)
    monkeypatch.setattr(tdb, "NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS", lookback_hours)
    monkeypatch.setattr(tdb, "NEWS_MONITOR_BRIEFING_MAX_EVENTS", max_events)
    if eng is not None:
        import app.db as db
        monkeypatch.setattr(db, "get_engine", lambda: eng)
    return tdb


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _seed_news_event(
    eng,
    *,
    article_id: int,
    symbol: str,
    severity: str,
    classified_at: datetime,
    event_type: str = "regulatory_action",
    rationale: str | None = "Sample rationale text.",
    headline: str = "Sample headline",
    source: str = "yahoo",
    url: str | None = None,
    relevance: str = "direct",
    is_material: int = 1,
):
    """Insert a news_articles_raw row + news_events row + link row.

    Note: the JOIN in the engine relies on `news_articles_raw.id ==
    news_events.article_id`, so we pre-insert news_articles_raw with the
    explicit id we want, and then insert news_events with the matching
    article_id.
    """
    if url is None:
        url = f"https://example.com/article/{article_id}"
    url_hash = f"hash_{article_id}"
    published_at = classified_at - timedelta(minutes=15)
    with eng.connect() as conn:
        conn.execute(
            text("""
                INSERT OR REPLACE INTO news_articles_raw
                  (id, url_hash, url, source, headline, body_excerpt,
                   published_at, classification_status)
                VALUES (:id, :h, :u, :src, :hl, :body, :pub, 'classified')
            """),
            {
                "id": article_id,
                "h": url_hash,
                "u": url,
                "src": source,
                "hl": headline,
                "body": "body excerpt",
                "pub": _iso(published_at),
            },
        )
        conn.execute(
            text("""
                INSERT OR REPLACE INTO news_events
                  (article_id, is_material, event_type, severity,
                   rationale, classified_at)
                VALUES (:aid, :mat, :et, :sev, :rat, :ts)
            """),
            {
                "aid": article_id,
                "mat": is_material,
                "et": event_type,
                "sev": severity,
                "rat": rationale,
                "ts": _iso(classified_at),
            },
        )
        conn.execute(
            text("""
                INSERT OR REPLACE INTO news_event_symbol_link
                  (article_id, symbol, relevance)
                VALUES (:aid, :sym, :rel)
            """),
            {"aid": article_id, "sym": symbol, "rel": relevance},
        )
        conn.commit()


def _seed_macro(eng):
    """Minimal macro seed so build_top_down_block returns a non-empty
    block that we can assert against."""
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, source)
            VALUES ('2026-04-15', 'cpi_yoy', 'spot', 2.4, 'fred')
        """))
        conn.commit()


# ---------------------------------------------------------------------------
# 1) Renders with seeded events
# ---------------------------------------------------------------------------


def test_recent_events_section_renders_with_seeded_events(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    _seed_news_event(
        eng,
        article_id=1,
        symbol="NVDA",
        severity="severe",
        classified_at=now - timedelta(hours=8),
        event_type="product_launch",
        rationale="Competitor announces new GPU at 30% lower TDP.",
        source="yahoo",
    )
    _seed_news_event(
        eng,
        article_id=2,
        symbol="NVDA",
        severity="high",
        classified_at=now - timedelta(days=2),
        event_type="regulatory_action",
        rationale="FTC opens antitrust inquiry into customer concentration.",
        source="prwire",
    )

    out = tdb.build_top_down_block(symbol="NVDA", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" in out
    assert "[SEVERE • product_launch" in out
    assert "[HIGH • regulatory_action" in out
    assert "8h ago" in out
    assert "2d ago" in out
    assert "Competitor announces new GPU at 30% lower TDP." in out
    assert "FTC opens antitrust inquiry into customer concentration." in out
    assert "(yahoo)" in out
    assert "(prwire)" in out


# ---------------------------------------------------------------------------
# 2) Flag off
# ---------------------------------------------------------------------------


def test_recent_events_section_omitted_when_flag_off(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, news_enabled=False, eng=eng)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    _seed_news_event(
        eng,
        article_id=10,
        symbol="NVDA",
        severity="severe",
        classified_at=now - timedelta(hours=2),
    )

    out = tdb.build_top_down_block(symbol="NVDA", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" not in out
    # Existing macro section still renders.
    assert "### MACRO ENVIRONMENT" in out


# ---------------------------------------------------------------------------
# 3) No events
# ---------------------------------------------------------------------------


def test_recent_events_section_omitted_when_no_events(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)
    out = tdb.build_top_down_block(symbol="NVDA", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" not in out
    assert "### MACRO ENVIRONMENT" in out


# ---------------------------------------------------------------------------
# 4) Truncation
# ---------------------------------------------------------------------------


def test_recent_events_truncates_to_top_5(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng, max_events=5)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    for i in range(8):
        _seed_news_event(
            eng,
            article_id=100 + i,
            symbol="NVDA",
            severity="high",
            classified_at=now - timedelta(hours=i + 1),
            event_type="event",
            rationale=f"Event number {i}.",
            source="yahoo",
        )

    out = tdb.build_top_down_block(symbol="NVDA", sector=None, industry=None)
    # Count rendered bullets in the section.
    section_start = out.index("### RECENT MATERIAL EVENTS")
    section = out[section_start:]
    bullet_count = sum(1 for line in section.splitlines() if line.startswith("- ["))
    assert bullet_count == 5


# ---------------------------------------------------------------------------
# 5) Severity ordering
# ---------------------------------------------------------------------------


def test_recent_events_severity_ordering(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    # Insert in shuffled order: medium, severe, high — ensure SEVERE
    # surfaces first regardless of insert order.
    _seed_news_event(
        eng, article_id=200, symbol="AMD", severity="medium",
        classified_at=now - timedelta(hours=1), event_type="medium_evt",
        rationale="Medium event.",
    )
    _seed_news_event(
        eng, article_id=201, symbol="AMD", severity="severe",
        classified_at=now - timedelta(hours=5), event_type="severe_evt",
        rationale="Severe event.",
    )
    _seed_news_event(
        eng, article_id=202, symbol="AMD", severity="high",
        classified_at=now - timedelta(hours=3), event_type="high_evt",
        rationale="High event.",
    )

    out = tdb.build_top_down_block(symbol="AMD", sector=None, industry=None)
    section_start = out.index("### RECENT MATERIAL EVENTS")
    section = out[section_start:]
    severe_idx = section.index("[SEVERE")
    high_idx = section.index("[HIGH")
    medium_idx = section.index("[MEDIUM")
    assert severe_idx < high_idx < medium_idx


# ---------------------------------------------------------------------------
# 6) Lookback window
# ---------------------------------------------------------------------------


def test_recent_events_lookback_window_enforced(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng, lookback_hours=72)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    _seed_news_event(
        eng, article_id=300, symbol="META", severity="high",
        classified_at=now - timedelta(hours=100),  # outside 72h
        event_type="stale_evt",
        rationale="Stale event from 100 hours ago.",
    )
    _seed_news_event(
        eng, article_id=301, symbol="META", severity="high",
        classified_at=now - timedelta(hours=10),  # inside 72h
        event_type="fresh_evt",
        rationale="Fresh event from 10 hours ago.",
    )

    out = tdb.build_top_down_block(symbol="META", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" in out
    assert "fresh_evt" in out
    assert "Fresh event from 10 hours ago." in out
    assert "stale_evt" not in out
    assert "Stale event from 100 hours ago." not in out


# ---------------------------------------------------------------------------
# 7) Low severity excluded
# ---------------------------------------------------------------------------


def test_recent_events_low_severity_excluded(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    for i in range(3):
        _seed_news_event(
            eng,
            article_id=400 + i,
            symbol="TSLA",
            severity="low",
            classified_at=now - timedelta(hours=i + 1),
            event_type="low_evt",
            rationale=f"Low severity event {i}.",
        )

    out = tdb.build_top_down_block(symbol="TSLA", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" not in out


# ---------------------------------------------------------------------------
# 8) Headline fallback when rationale null
# ---------------------------------------------------------------------------


def test_recent_events_falls_back_to_headline_when_rationale_null(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    _seed_news_event(
        eng,
        article_id=500,
        symbol="GOOG",
        severity="severe",
        classified_at=now - timedelta(hours=4),
        event_type="lawsuit",
        rationale=None,
        headline="DOJ files antitrust complaint",
        source="prwire",
    )

    out = tdb.build_top_down_block(symbol="GOOG", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" in out
    assert "DOJ files antitrust complaint" in out
    assert "(prwire)" in out


# ---------------------------------------------------------------------------
# 9) Failure isolation
# ---------------------------------------------------------------------------


def test_recent_events_section_failure_does_not_break_briefing(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)

    def _boom(*args, **kwargs):
        raise RuntimeError("synthetic news subsection failure")

    monkeypatch.setattr(tdb, "_render_recent_events_section", _boom)

    out = tdb.build_top_down_block(symbol="NVDA", sector=None, industry=None)
    # The 4 existing subsections still render — at minimum macro.
    assert "### MACRO ENVIRONMENT" in out
    # And the recent-events section is absent because the helper raised.
    assert "### RECENT MATERIAL EVENTS" not in out


# ---------------------------------------------------------------------------
# 10) Adjacent relevance still counts
# ---------------------------------------------------------------------------


def test_recent_events_uses_link_table_relevance_tiers(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, eng=eng)
    _seed_macro(eng)
    now = datetime.now(timezone.utc)
    _seed_news_event(
        eng,
        article_id=600,
        symbol="AVGO",
        severity="high",
        classified_at=now - timedelta(hours=6),
        event_type="peer_event",
        rationale="Peer-tier event flowing through adjacency.",
        relevance="adjacent",
    )

    out = tdb.build_top_down_block(symbol="AVGO", sector=None, industry=None)
    assert "### RECENT MATERIAL EVENTS" in out
    assert "Peer-tier event flowing through adjacency." in out
