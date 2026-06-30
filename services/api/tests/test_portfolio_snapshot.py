from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import portfolio_snapshot as ps


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.portfolio_snapshot.get_engine", lambda: eng)
    monkeypatch.setattr(ps, "PORTFOLIO_SNAPSHOT_ENABLED", True)
    return eng


PAYLOAD = {"type": "portfolio_diagnostic", "ok": True,
           "concentration": {"max_single": {"symbol": "NVDA", "weight": 26.8}},
           "missing_sectors": ["Utilities"]}


def test_persist_then_fetch_roundtrip(db_engine):
    assert ps.persist_portfolio_snapshot("u1", PAYLOAD, account_id="MAIN", region="us") is True
    got = ps.fetch_portfolio_snapshot("u1", "MAIN", "us")
    assert got is not None
    assert got["concentration"]["max_single"]["symbol"] == "NVDA"
    assert got["_from_snapshot"] is True  # marks a read-through hit
    # two reads return identical persisted numbers (one source of truth)
    got2 = ps.fetch_portfolio_snapshot("u1", "MAIN", "us")
    assert got2["concentration"] == got["concentration"]


def test_upsert_replaces_not_duplicates(db_engine):
    ps.persist_portfolio_snapshot("u1", {"v": 1}, account_id="MAIN")
    ps.persist_portfolio_snapshot("u1", {"v": 2}, account_id="MAIN")
    got = ps.fetch_portfolio_snapshot("u1", "MAIN", "us")
    assert got["v"] == 2
    with db_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM portfolio_analytics_snapshot WHERE user_id='u1'")).scalar()
    assert n == 1  # upsert, not append


def test_staleness_returns_none(db_engine):
    ps.persist_portfolio_snapshot("u1", PAYLOAD, account_id="MAIN")
    # 0-hour TTL → anything is stale
    assert ps.fetch_portfolio_snapshot("u1", "MAIN", "us", max_age_hours=0) is None


def test_invalidate(db_engine):
    ps.persist_portfolio_snapshot("u1", PAYLOAD, account_id="MAIN")
    ps.invalidate_portfolio_snapshot("u1")
    assert ps.fetch_portfolio_snapshot("u1", "MAIN", "us") is None


def test_disabled_is_noop(db_engine, monkeypatch):
    monkeypatch.setattr(ps, "PORTFOLIO_SNAPSHOT_ENABLED", False)
    assert ps.persist_portfolio_snapshot("u1", PAYLOAD) is False
    assert ps.fetch_portfolio_snapshot("u1") is None


def test_schema_version_mismatch_is_a_miss(db_engine):
    # A snapshot persisted under an OLD schema version must NOT be served after a
    # version bump (so an assembly fix auto-invalidates stale blobs).
    ps.persist_portfolio_snapshot("u1", PAYLOAD, account_id="MAIN")
    assert ps.fetch_portfolio_snapshot("u1", "MAIN", "us") is not None  # current version hits
    # simulate a deploy that bumped the schema version
    import app.engines.portfolio_snapshot as mod
    old = mod.SNAPSHOT_SCHEMA_VERSION
    try:
        mod.SNAPSHOT_SCHEMA_VERSION = old + "-next"
        assert ps.fetch_portfolio_snapshot("u1", "MAIN", "us") is None  # stale → miss
    finally:
        mod.SNAPSHOT_SCHEMA_VERSION = old


def test_scope_isolation(db_engine):
    ps.persist_portfolio_snapshot("u1", {"v": "a"}, account_id="MAIN", region="us")
    ps.persist_portfolio_snapshot("u1", {"v": "b"}, account_id="IRA", region="us")
    assert ps.fetch_portfolio_snapshot("u1", "MAIN", "us")["v"] == "a"
    assert ps.fetch_portfolio_snapshot("u1", "IRA", "us")["v"] == "b"
