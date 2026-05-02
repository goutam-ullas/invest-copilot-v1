"""Tests for the Phase C news-driven reanalysis trigger.

Covers `_check_news_events` and its integration with
`detect_reanalysis_candidates`. Mirrors the SQLite-fixture pattern used
in test_reanalysis_triggers.py / test_news_classifier.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Migrations don't create analyst_research (it's defined elsewhere by the
    # runtime); create the slim version the trigger queries against.
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                user_id TEXT,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                model_version TEXT
            )
        """))
        conn.commit()
    return eng


@pytest.fixture(autouse=True)
def _enable_news_trigger(monkeypatch):
    """Default to enabled so tests don't have to set it case-by-case.
    Disabled-flag test overrides this explicitly."""
    monkeypatch.setattr(
        "app.engines.reanalysis_triggers.TRIGGER_NEWS_EVENTS_ENABLED",
        True,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _seed_freshness(conn, symbol: str, when: datetime, source: str = "lead_analyst"):
    conn.execute(
        text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES (:sym, :src, 'us', :ts)"
        ),
        {"sym": symbol, "src": source, "ts": _iso(when)},
    )


def _seed_news_event(
    conn,
    *,
    article_id: int,
    severity: str,
    classified_at: datetime,
    symbol: str,
    relevance: str = "direct",
    is_material: int = 1,
):
    conn.execute(
        text(
            "INSERT OR REPLACE INTO news_events "
            "(article_id, is_material, severity, classified_at) "
            "VALUES (:aid, :mat, :sev, :ts)"
        ),
        {
            "aid": article_id,
            "mat": is_material,
            "sev": severity,
            "ts": _iso(classified_at),
        },
    )
    conn.execute(
        text(
            "INSERT OR REPLACE INTO news_event_symbol_link "
            "(article_id, symbol, relevance) VALUES (:aid, :sym, :rel)"
        ),
        {"aid": article_id, "sym": symbol, "rel": relevance},
    )


def _seed_analyst_research_run(conn, symbol: str, when: datetime):
    conn.execute(
        text(
            "INSERT INTO analyst_research (symbol, region, run_ts, model_version) "
            "VALUES (:sym, 'us', :ts, 'lead_analyst:v1')"
        ),
        {"sym": symbol, "ts": _iso(when)},
    )


def _load_freshness(eng):
    from app.engines.reanalysis_triggers import _load_debate_freshness
    with eng.connect() as conn:
        return _load_debate_freshness(conn, "us")


# ---------------------------------------------------------------------------
# Sub-query 1 — SEVERE
# ---------------------------------------------------------------------------

def test_severe_event_triggers_immediately(db_engine):
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=10)
    severe_at = now - timedelta(hours=2)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "NVDA", last_la)
        _seed_news_event(
            conn,
            article_id=1,
            severity="severe",
            classified_at=severe_at,
            symbol="NVDA",
            relevance="direct",
        )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "NVDA" in triggered


# ---------------------------------------------------------------------------
# Sub-query 2 — HIGH (with throttle)
# ---------------------------------------------------------------------------

def test_high_event_triggers_when_no_recent_la_run(db_engine):
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=10)  # >> 48h
    high_at = now - timedelta(hours=3)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "AMD", last_la)
        _seed_news_event(
            conn,
            article_id=2,
            severity="high",
            classified_at=high_at,
            symbol="AMD",
            relevance="direct",
        )
        # analyst_research row is also old enough to not throttle.
        _seed_analyst_research_run(conn, "AMD", last_la)
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "AMD" in triggered


def test_high_event_throttled_when_recent_la_run(db_engine):
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    # Last LA freshness is old enough for the "after-last-analysis" check to
    # pass, but a *recent* analyst_research row is within the dedup window.
    last_la = now - timedelta(days=10)
    recent_la_run = now - timedelta(hours=6)  # < 48h
    high_at = now - timedelta(hours=2)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "INTC", last_la)
        _seed_news_event(
            conn,
            article_id=3,
            severity="high",
            classified_at=high_at,
            symbol="INTC",
            relevance="direct",
        )
        _seed_analyst_research_run(conn, "INTC", recent_la_run)
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "INTC" not in triggered


# ---------------------------------------------------------------------------
# Sub-query 3 — MEDIUM aggregate
# ---------------------------------------------------------------------------

def test_medium_aggregate_3_in_7_days_triggers(db_engine):
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=30)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "META", last_la)
        for i, hours_ago in enumerate([6, 30, 100]):
            _seed_news_event(
                conn,
                article_id=100 + i,
                severity="medium",
                classified_at=now - timedelta(hours=hours_ago),
                symbol="META",
                relevance="direct",
            )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "META" in triggered


def test_medium_aggregate_2_in_7_days_does_not_trigger(db_engine):
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=30)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "GOOG", last_la)
        for i, hours_ago in enumerate([6, 30]):
            _seed_news_event(
                conn,
                article_id=200 + i,
                severity="medium",
                classified_at=now - timedelta(hours=hours_ago),
                symbol="GOOG",
                relevance="direct",
            )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "GOOG" not in triggered


def test_medium_outside_window_excluded(db_engine):
    """3 medium events but only 2 within the 7-day window → don't trigger."""
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=30)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "AAPL", last_la)
        # 2 within window
        _seed_news_event(
            conn,
            article_id=300,
            severity="medium",
            classified_at=now - timedelta(days=1),
            symbol="AAPL",
        )
        _seed_news_event(
            conn,
            article_id=301,
            severity="medium",
            classified_at=now - timedelta(days=4),
            symbol="AAPL",
        )
        # 1 outside window
        _seed_news_event(
            conn,
            article_id=302,
            severity="medium",
            classified_at=now - timedelta(days=10),
            symbol="AAPL",
        )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "AAPL" not in triggered


# ---------------------------------------------------------------------------
# Severity policy
# ---------------------------------------------------------------------------

def test_low_severity_ignored(db_engine):
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=30)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "TSLA", last_la)
        for i in range(5):
            _seed_news_event(
                conn,
                article_id=400 + i,
                severity="low",
                classified_at=now - timedelta(hours=i + 1),
                symbol="TSLA",
                relevance="direct",
            )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert "TSLA" not in triggered


# ---------------------------------------------------------------------------
# Caps & dedup
# ---------------------------------------------------------------------------

def test_news_max_candidates_cap_respected(db_engine, monkeypatch):
    from app.engines import reanalysis_triggers
    from app.engines.reanalysis_triggers import _check_news_events

    monkeypatch.setattr(reanalysis_triggers, "TRIGGER_MAX_NEWS_CANDIDATES", 20)

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=10)

    with db_engine.connect() as conn:
        for i in range(30):
            sym = f"S{i:03d}"
            _seed_freshness(conn, sym, last_la)
            _seed_news_event(
                conn,
                article_id=500 + i,
                severity="severe",
                classified_at=now - timedelta(hours=1),
                symbol=sym,
                relevance="direct",
            )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert len(triggered) == 20


def test_dedup_across_relevance_tiers(db_engine):
    """Same symbol with both 'direct' and 'adjacent' link rows for the same
    article counts once, not twice."""
    from app.engines.reanalysis_triggers import _check_news_events

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=10)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "AVGO", last_la)
        # Single event with two link rows for the same symbol at different
        # relevance tiers.
        conn.execute(
            text(
                "INSERT OR REPLACE INTO news_events "
                "(article_id, is_material, severity, classified_at) "
                "VALUES (:aid, 1, 'severe', :ts)"
            ),
            {"aid": 600, "ts": _iso(now - timedelta(hours=1))},
        )
        conn.execute(
            text(
                "INSERT OR REPLACE INTO news_event_symbol_link "
                "(article_id, symbol, relevance) VALUES (:aid, 'AVGO', 'direct')"
            ),
            {"aid": 600},
        )
        # Composite PK is (article_id, symbol) — adding a second row for the
        # same (600, 'AVGO') would conflict, so use a second event id but
        # same symbol with a different relevance tier.
        conn.execute(
            text(
                "INSERT OR REPLACE INTO news_events "
                "(article_id, is_material, severity, classified_at) "
                "VALUES (:aid, 1, 'severe', :ts)"
            ),
            {"aid": 601, "ts": _iso(now - timedelta(hours=2))},
        )
        conn.execute(
            text(
                "INSERT OR REPLACE INTO news_event_symbol_link "
                "(article_id, symbol, relevance) VALUES (:aid, 'AVGO', 'adjacent')"
            ),
            {"aid": 601},
        )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    # Symbol present exactly once, not duplicated.
    assert triggered.count("AVGO") == 1


# ---------------------------------------------------------------------------
# Disabled flag
# ---------------------------------------------------------------------------

def test_disabled_flag_short_circuits(db_engine, monkeypatch):
    from app.engines import reanalysis_triggers
    from app.engines.reanalysis_triggers import _check_news_events

    monkeypatch.setattr(reanalysis_triggers, "TRIGGER_NEWS_EVENTS_ENABLED", False)

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=10)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "NFLX", last_la)
        _seed_news_event(
            conn,
            article_id=700,
            severity="severe",
            classified_at=now - timedelta(hours=1),
            symbol="NFLX",
            relevance="direct",
        )
        conn.commit()

    freshness = _load_freshness(db_engine)
    with db_engine.connect() as conn:
        triggered = _check_news_events(conn, freshness, "us")
    assert triggered == []


# ---------------------------------------------------------------------------
# Integration with detect_reanalysis_candidates
# ---------------------------------------------------------------------------

def test_news_trigger_integrates_into_detect_candidates(db_engine, monkeypatch):
    from app.engines import reanalysis_triggers
    from app.engines.reanalysis_triggers import detect_reanalysis_candidates

    monkeypatch.setattr(reanalysis_triggers, "get_engine", lambda: db_engine)
    # Don't filter relevant universe — accept all triggered.
    monkeypatch.setattr(
        reanalysis_triggers, "_get_relevant_symbols", lambda eng, region: set()
    )

    now = datetime.now(timezone.utc)
    last_la = now - timedelta(days=10)

    with db_engine.connect() as conn:
        _seed_freshness(conn, "ORCL", last_la)
        _seed_news_event(
            conn,
            article_id=800,
            severity="severe",
            classified_at=now - timedelta(hours=1),
            symbol="ORCL",
            relevance="direct",
        )
        conn.commit()

    result = detect_reanalysis_candidates(region="us")
    assert result["ok"] is True
    assert "ORCL" in result["triggers"]["news_event"]
    assert "ORCL" in result["candidates"]


def test_news_trigger_failure_does_not_kill_other_triggers(db_engine, monkeypatch):
    """If _check_news_events raises, the other 5 triggers must still run and
    contribute their candidates."""
    from app.engines import reanalysis_triggers
    from app.engines.reanalysis_triggers import detect_reanalysis_candidates

    monkeypatch.setattr(reanalysis_triggers, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        reanalysis_triggers, "_get_relevant_symbols", lambda eng, region: set()
    )

    def _boom(*args, **kwargs):
        raise RuntimeError("synthetic news trigger failure")

    monkeypatch.setattr(reanalysis_triggers, "_check_news_events", _boom)

    today = datetime.now(timezone.utc).date()
    last_la = (datetime.now(timezone.utc) - timedelta(days=30))
    report_date = (today - timedelta(days=5)).isoformat()

    # Seed a normal earnings trigger so we can prove the other 5 still run.
    with db_engine.connect() as conn:
        _seed_freshness(conn, "AAPL", last_la)
        conn.execute(
            text(
                "INSERT INTO earnings_calendar (symbol, region, report_date) "
                "VALUES ('AAPL', 'us', :rd)"
            ),
            {"rd": report_date},
        )
        conn.commit()

    result = detect_reanalysis_candidates(region="us")
    assert result["ok"] is True
    # News trigger entry exists but is empty (savepoint rolled back).
    assert result["triggers"]["news_event"] == []
    # Earnings trigger still fired.
    assert "AAPL" in result["triggers"]["earnings"]
    assert "AAPL" in result["candidates"]
