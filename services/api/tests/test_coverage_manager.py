# tests/test_coverage_manager.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.coverage_manager import (
    add_to_coverage,
    get_coverage,
    get_symbols,
    get_coverage_tier,
    is_active_coverage,
    set_tier,
    remove_from_coverage,
    auto_promote_from_screener,
    get_all_active_coverage_symbols,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture(autouse=True)
def _disable_plan_enforcement(monkeypatch):
    """Disable plan enforcement in coverage_manager tests (tested separately in test_coverage_slots.py)."""
    monkeypatch.setattr("app.engines.coverage_manager.COVERAGE_PLAN_ENFORCEMENT", False)


# ---------------------------------------------------------------------------
# add_to_coverage
# ---------------------------------------------------------------------------

def test_add_to_coverage_new(db_engine, monkeypatch):
    """Add AAPL as 'discovery' → ok=True, action='added'."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    result = add_to_coverage("user1", "AAPL", tier="discovery")
    assert result["ok"] is True
    assert result["action"] == "added"
    assert result["tier"] == "discovery"

    symbols = get_symbols("user1")
    assert "AAPL" in symbols


def test_add_to_coverage_update_tier(db_engine, monkeypatch):
    """Add AAPL again with 'watching' → ok=True, action='updated'."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="discovery")
    result = add_to_coverage("user1", "AAPL", tier="watching")
    assert result["ok"] is True
    assert result["action"] == "updated"
    assert result["tier"] == "watching"

    tier = get_coverage_tier("user1", "AAPL")
    assert tier == "watching"


def test_add_to_coverage_invalid_tier(db_engine, monkeypatch):
    """Invalid tier returns ok=False."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    result = add_to_coverage("user1", "AAPL", tier="invalid_tier")
    assert result["ok"] is False
    assert "Invalid tier" in result["error"]


def test_add_to_coverage_readd_after_remove(db_engine, monkeypatch):
    """Remove then re-add a symbol — should insert new row."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="discovery")
    remove_from_coverage("user1", "AAPL")
    result = add_to_coverage("user1", "AAPL", tier="watching")
    assert result["ok"] is True
    assert result["action"] == "added"
    assert get_coverage_tier("user1", "AAPL") == "watching"


# ---------------------------------------------------------------------------
# set_tier
# ---------------------------------------------------------------------------

def test_set_tier_promotes(db_engine, monkeypatch):
    """Promote AAPL to active_coverage → is_active_coverage returns True."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="discovery")
    result = set_tier("user1", "AAPL", new_tier="active_coverage")
    assert result["ok"] is True
    assert result["previous_tier"] == "discovery"
    assert result["new_tier"] == "active_coverage"
    assert is_active_coverage("user1", "AAPL") is True


def test_set_tier_not_in_coverage(db_engine, monkeypatch):
    """set_tier on a symbol not in coverage returns ok=False."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    result = set_tier("user1", "TSLA", new_tier="watching")
    assert result["ok"] is False
    assert "not in coverage" in result["error"]


def test_set_tier_cap_enforced(db_engine, monkeypatch):
    """Adding more than MAX_ACTIVE_COVERAGE symbols to active_coverage returns error."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.MAX_ACTIVE_COVERAGE", 3)

    symbols = [f"SYM{i}" for i in range(3)]
    for sym in symbols:
        r = add_to_coverage("user1", sym, tier="active_coverage")
        assert r["ok"] is True

    # 4th should fail
    result = add_to_coverage("user1", "SYM99", tier="active_coverage")
    assert result["ok"] is False
    assert "full" in result["error"].lower() or "cap" in result["error"].lower()


def test_set_tier_cap_enforced_via_set_tier(db_engine, monkeypatch):
    """Promoting to active_coverage via set_tier also respects the cap."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.MAX_ACTIVE_COVERAGE", 2)

    add_to_coverage("user1", "AAPL", tier="active_coverage")
    add_to_coverage("user1", "MSFT", tier="active_coverage")
    add_to_coverage("user1", "GOOG", tier="discovery")

    result = set_tier("user1", "GOOG", new_tier="active_coverage")
    assert result["ok"] is False
    assert "full" in result["error"].lower() or "cap" in result["error"].lower()


# ---------------------------------------------------------------------------
# remove_from_coverage
# ---------------------------------------------------------------------------

def test_remove_from_coverage(db_engine, monkeypatch):
    """Add then remove AAPL → is_active_coverage returns False, tier is None."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="active_coverage")
    assert is_active_coverage("user1", "AAPL") is True

    result = remove_from_coverage("user1", "AAPL")
    assert result["ok"] is True
    assert is_active_coverage("user1", "AAPL") is False
    assert get_coverage_tier("user1", "AAPL") is None


def test_remove_from_coverage_not_found(db_engine, monkeypatch):
    """Removing a symbol not in coverage returns ok=False."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    result = remove_from_coverage("user1", "UNKNOWN")
    assert result["ok"] is False


# ---------------------------------------------------------------------------
# auto_promote_from_screener
# ---------------------------------------------------------------------------

def _seed_screen_results(db_engine, symbols: list[str]) -> None:
    with db_engine.connect() as conn:
        # screen_results is created by the screener engine, not migrations; create minimal version
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol  TEXT NOT NULL,
                region  TEXT DEFAULT 'us',
                user_id TEXT,
                rank    INTEGER,
                run_ts  TEXT
            )
        """))
        for i, sym in enumerate(symbols, start=1):
            conn.execute(text(
                "INSERT INTO screen_results(symbol, region, rank, run_ts) "
                "VALUES (:sym, 'us', :rank, '2026-02-28T00:00:00')"
            ), {"sym": sym, "rank": i})
        conn.commit()


def test_auto_promote_from_screener(db_engine, monkeypatch):
    """Seed screen_results with 5 symbols → auto_promote adds them as discovery."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    syms = ["AAPL", "MSFT", "GOOG", "AMZN", "META"]
    _seed_screen_results(db_engine, syms)

    result = auto_promote_from_screener("user1", region="us", top_n=5)
    assert result["ok"] is True
    assert result["added"] == 5

    coverage = get_coverage("user1", tier="discovery")
    covered_syms = {r["symbol"] for r in coverage}
    for sym in syms:
        assert sym in covered_syms


def test_auto_promote_skips_existing(db_engine, monkeypatch):
    """Symbols already in coverage are not re-added."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    _seed_screen_results(db_engine, ["AAPL", "MSFT"])
    add_to_coverage("user1", "AAPL", tier="watching")

    result = auto_promote_from_screener("user1", region="us", top_n=5)
    assert result["ok"] is True
    assert result["added"] == 1  # only MSFT added; AAPL already present

    assert get_coverage_tier("user1", "AAPL") == "watching"  # tier unchanged


# ---------------------------------------------------------------------------
# get_all_active_coverage_symbols
# ---------------------------------------------------------------------------

def test_get_all_active_coverage_symbols(db_engine, monkeypatch):
    """Cross-user: AAPL for user1, MSFT for user2 → both returned."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="active_coverage")
    add_to_coverage("user2", "MSFT", tier="active_coverage")
    add_to_coverage("user1", "GOOG", tier="watching")  # excluded (not active_coverage)

    symbols = get_all_active_coverage_symbols(region="us")
    assert "AAPL" in symbols
    assert "MSFT" in symbols
    assert "GOOG" not in symbols


def test_get_all_active_coverage_symbols_empty(db_engine, monkeypatch):
    """No active coverage → empty list."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    assert get_all_active_coverage_symbols() == []


# ---------------------------------------------------------------------------
# get_coverage_tier
# ---------------------------------------------------------------------------

def test_get_coverage_tier_unknown(db_engine, monkeypatch):
    """Unknown symbol → None."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    assert get_coverage_tier("user1", "UNKNOWN") is None


def test_get_coverage_tier_known(db_engine, monkeypatch):
    """Known symbol → correct tier."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="watching")
    assert get_coverage_tier("user1", "AAPL") == "watching"


def test_get_coverage_tier_user_isolation(db_engine, monkeypatch):
    """Coverage is per-user: user1's coverage is not visible to user2."""
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    add_to_coverage("user1", "AAPL", tier="active_coverage")
    assert get_coverage_tier("user2", "AAPL") is None
