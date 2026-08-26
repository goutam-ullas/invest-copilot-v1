"""Guards for the public research endpoint that feeds the /research/<sym> SEO pages.

The bug these exist for: `_fetch_public_research` ran three lookups inside one
try block, and the sector lookup targeted a column that does not exist in
production. The UndefinedColumn aborted the transaction, the whole payload came
back None, the route 404'd, and all 50 pre-rendered symbol pages shipped
`noindex` — while the verdicts, sectors and prices were all present in the DB.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'seo.db'}")
    run_migrations(engine=eng)
    # analyst_rankings is adopted as a Postgres-only migration, so the runner
    # does not create it on SQLite. company_profiles and market_price_daily do
    # come from migrations — if either ever stops being created, the sector /
    # price assertions below fail loudly rather than silently passing on None.
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
              id            INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol        TEXT NOT NULL,
              analyst_view  TEXT,
              conviction    INTEGER,
              upside_pct    REAL,
              run_ts        TEXT
            )
        """))
        conn.commit()
    return eng


def _seed(eng, *, verdict=True, sector=True, price=True):
    with eng.connect() as conn:
        if verdict:
            conn.execute(text(
                "INSERT INTO analyst_rankings (symbol, analyst_view, conviction, upside_pct, run_ts) "
                "VALUES ('NVDA', 'NEUTRAL', 51, -0.3187, '2026-08-01')"))
        if sector:
            conn.execute(text(
                "INSERT INTO company_profiles (symbol, sector) VALUES ('NVDA', 'Technology')"))
        if price:
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES ('NVDA', 'us', '2026-08-01', 178.5)"))
        conn.commit()


def _fetch(monkeypatch, eng, symbol="NVDA"):
    import app.routes.engines as E
    monkeypatch.setattr(E, "get_engine", lambda: eng)
    E._PUBLIC_RESEARCH_CACHE.clear()
    return E._fetch_public_research(symbol)


def test_returns_full_payload(db_engine, monkeypatch):
    _seed(db_engine)
    r = _fetch(monkeypatch, db_engine)
    assert r is not None
    assert r["analyst_view"] == "NEUTRAL"
    assert r["sector"] == "Technology"
    assert r["latest_price"] == pytest.approx(178.5)
    # upside_pct stays a FRACTION; the frontend multiplies by 100.
    assert r["upside_pct"] == pytest.approx(-0.3187)


def test_sector_column_is_queryable_where_the_code_looks_for_it(db_engine):
    """The original defect: the query named a table/column combination that
    does not exist. Assert the one the code now uses actually resolves."""
    with db_engine.connect() as conn:
        conn.execute(text("SELECT sector FROM company_profiles LIMIT 1")).fetchall()


def test_a_broken_optional_lookup_cannot_suppress_the_verdict(db_engine, monkeypatch):
    """The heart of it. Drop the sector source entirely and the payload must
    still carry the verdict and the price."""
    _seed(db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("DROP TABLE company_profiles"))
        conn.commit()
    r = _fetch(monkeypatch, db_engine)
    assert r is not None, "a failed optional lookup nulled the whole payload"
    assert r["analyst_view"] == "NEUTRAL"
    assert r["latest_price"] == pytest.approx(178.5)
    assert r["sector"] is None


def test_returns_none_when_nothing_resolves(db_engine, monkeypatch):
    """No data at all must still 404, so the page stays noindex rather than
    publishing an empty shell."""
    assert _fetch(monkeypatch, db_engine) is None


def test_failures_are_not_cached(db_engine, monkeypatch):
    """A transient failure used to be pinned by @lru_cache for the lifetime of
    the process, permanently 404ing that symbol."""
    import app.routes.engines as E
    monkeypatch.setattr(E, "get_engine", lambda: db_engine)
    E._PUBLIC_RESEARCH_CACHE.clear()

    assert E._cached_public_research("NVDA") is None   # nothing seeded yet
    _seed(db_engine)                                    # data arrives
    r = E._cached_public_research("NVDA")
    assert r is not None and r["analyst_view"] == "NEUTRAL"


def test_successes_are_cached(db_engine, monkeypatch):
    import app.routes.engines as E
    monkeypatch.setattr(E, "get_engine", lambda: db_engine)
    E._PUBLIC_RESEARCH_CACHE.clear()
    _seed(db_engine)
    assert E._cached_public_research("NVDA") is not None
    assert "NVDA" in E._PUBLIC_RESEARCH_CACHE
