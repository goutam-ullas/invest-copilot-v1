"""Tests for symbol_priority + pipeline_orchestrator."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.symbol_priority import (
    is_fresh,
    mark_refreshed,
    get_stale_sources,
    get_hot_symbols,
    get_warm_symbols,
    get_cold_symbols,
    FRESHNESS_HOURS,
)
from app.engines.pipeline_orchestrator import (
    ensure_fresh,
    run_orchestrated_refresh,
    promote_symbols_to_hot,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── symbol_priority tests ────────────────────────────────────────────

def test_is_fresh_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    assert is_fresh("AAPL", "consensus") is False


def test_mark_and_is_fresh(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    mark_refreshed("AAPL", "consensus")
    assert is_fresh("AAPL", "consensus") is True


def test_mark_refreshed_upsert(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    mark_refreshed("AAPL", "consensus")
    mark_refreshed("AAPL", "consensus")  # should not raise
    assert is_fresh("AAPL", "consensus") is True


def test_get_stale_sources_all_stale(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    stale = get_stale_sources("AAPL", ["consensus", "price"])
    assert "consensus" in stale
    assert "price" in stale


def test_get_stale_sources_partial(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    mark_refreshed("AAPL", "consensus")
    stale = get_stale_sources("AAPL", ["consensus", "price"])
    assert "consensus" not in stale
    assert "price" in stale


def test_get_hot_symbols_from_holdings(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost) "
            "VALUES ('a1', 'AAPL', 'u1', 10, 150), ('a1', 'MSFT', 'u1', 5, 400)"
        ))
        conn.commit()
    hot = get_hot_symbols()
    assert "AAPL" in hot
    assert "MSFT" in hot


def test_get_cold_symbols_empty_when_no_screen(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    cold = get_cold_symbols(top_n=10)
    assert cold == []  # no screen_results table data → empty


# ── pipeline_orchestrator tests ────────────────────────────────────

def test_ensure_fresh_all_fresh(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.pipeline_orchestrator.get_engine", lambda: db_engine)
    mark_refreshed("AAPL", "consensus")
    mark_refreshed("AAPL", "price")
    mark_refreshed("AAPL", "technical")
    mark_refreshed("AAPL", "ratings")
    result = ensure_fresh("AAPL")
    assert result["fresh"] is True
    assert result["refreshed"] == []


def test_ensure_fresh_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.pipeline_orchestrator.ORCHESTRATOR_ENABLED", False)
    result = ensure_fresh("AAPL")
    assert result["skipped"] is True


def test_run_orchestrated_refresh_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.pipeline_orchestrator.ORCHESTRATOR_ENABLED", False)
    result = run_orchestrated_refresh()
    assert result["ok"] is True
    assert result["skipped"] is True


def test_run_orchestrated_refresh_no_symbols(db_engine, monkeypatch):
    from app.engines.coverage_manager import invalidate_lifecycle_check
    from app.engines.pipeline_orchestrator import BENCHMARK_SYMBOLS
    invalidate_lifecycle_check()
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.pipeline_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    # The default (covered-universe) path resolves its symbol set via
    # covered_universe.get_engine, which is a separate import — without this
    # mock it queries the real production DB and triggers live network refreshes.
    monkeypatch.setattr("app.engines.covered_universe.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.pipeline_orchestrator.ORCHESTRATOR_ENABLED", True)
    # Benchmark symbols refresh every cycle regardless of coverage; mark them
    # fresh so the loop doesn't make live price calls against the empty test DB.
    for bsym in BENCHMARK_SYMBOLS:
        mark_refreshed(bsym, "price", region="us")
    result = run_orchestrated_refresh()
    assert result["ok"] is True
    # Default (covered-universe) path returns held/opportunities/recently_researched
    # counts; with an empty DB the covered universe is empty, so all are 0.
    assert result["stats"]["held"] == 0
    assert result["stats"]["opportunities"] == 0
    assert result["stats"]["recently_researched"] == 0


def test_promote_symbols_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.pipeline_orchestrator.ORCHESTRATOR_ENABLED", False)
    result = promote_symbols_to_hot(["AAPL", "MSFT"])
    assert result["ok"] is True
    assert result["skipped"] is True


def test_freshness_hours_has_all_sources():
    expected = {"consensus", "price", "technical", "sentiment", "ratings", "forensic", "institutional"}
    assert expected <= set(FRESHNESS_HOURS.keys())
