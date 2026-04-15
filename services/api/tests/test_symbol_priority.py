"""Tests for symbol_priority.py — freshness tracking and hot/warm/cold priority queues."""
from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# FRESHNESS_HOURS configuration
# ---------------------------------------------------------------------------

def test_freshness_hours_contains_all_expected_sources():
    """FRESHNESS_HOURS should contain thresholds for all known data sources."""
    from app.engines.symbol_priority import FRESHNESS_HOURS
    expected = {
        "consensus", "price", "technical", "sentiment", "ratings",
        "forensic", "institutional", "comps", "insider", "forward_model",
        "etf_constituents", "etf_analysis", "analyst_debate", "lead_analyst",
    }
    assert expected <= set(FRESHNESS_HOURS.keys())


def test_freshness_hours_values():
    """Verify specific freshness thresholds match expected values."""
    from app.engines.symbol_priority import FRESHNESS_HOURS
    assert FRESHNESS_HOURS["consensus"] == 24
    assert FRESHNESS_HOURS["price"] == 2
    assert FRESHNESS_HOURS["technical"] == 4
    assert FRESHNESS_HOURS["sentiment"] == 168  # 7 days
    assert FRESHNESS_HOURS["lead_analyst"] == 336  # 14 days
    assert FRESHNESS_HOURS["analyst_debate"] == 336  # 14 days


# ---------------------------------------------------------------------------
# is_fresh / mark_refreshed
# ---------------------------------------------------------------------------

def test_is_fresh_returns_false_when_no_data(db_engine, monkeypatch):
    """Symbol with no freshness record should be stale."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import is_fresh
    assert is_fresh("AAPL", "consensus") is False


def test_mark_refreshed_then_is_fresh(db_engine, monkeypatch):
    """After mark_refreshed, is_fresh should return True."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import mark_refreshed, is_fresh
    mark_refreshed("AAPL", "consensus", region="us")
    assert is_fresh("AAPL", "consensus", region="us") is True


def test_is_fresh_custom_max_age(db_engine, monkeypatch):
    """is_fresh with a very short max_age should detect stale data."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import mark_refreshed, is_fresh

    # Mark as refreshed, then check with absurdly short max_age (0.0001 hours = 0.36 seconds)
    mark_refreshed("AAPL", "price", region="us")
    # With default threshold (2h), should be fresh
    assert is_fresh("AAPL", "price", region="us") is True
    # With custom very short threshold, should be stale (since time has passed)
    import time
    time.sleep(0.01)
    assert is_fresh("AAPL", "price", max_age_hours=0.000001, region="us") is False


def test_mark_refreshed_upserts(db_engine, monkeypatch):
    """Calling mark_refreshed twice should update (not duplicate) the record."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import mark_refreshed

    mark_refreshed("AAPL", "consensus", region="us")
    mark_refreshed("AAPL", "consensus", region="us")

    with db_engine.connect() as conn:
        count = conn.execute(text(
            "SELECT COUNT(*) FROM data_freshness "
            "WHERE symbol = 'AAPL' AND source = 'consensus' AND region = 'us'"
        )).scalar()
    assert count == 1


def test_mark_refreshed_sets_next_due(db_engine, monkeypatch):
    """mark_refreshed should set next_due based on FRESHNESS_HOURS."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import mark_refreshed, FRESHNESS_HOURS

    mark_refreshed("AAPL", "lead_analyst", region="us")

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT last_refreshed, next_due FROM data_freshness "
            "WHERE symbol = 'AAPL' AND source = 'lead_analyst'"
        )).fetchone()
    assert row is not None
    last = datetime.fromisoformat(row[0])
    next_due = datetime.fromisoformat(row[1])
    diff_hours = (next_due - last).total_seconds() / 3600
    assert abs(diff_hours - FRESHNESS_HOURS["lead_analyst"]) < 1


# ---------------------------------------------------------------------------
# get_stale_sources
# ---------------------------------------------------------------------------

def test_get_stale_sources_all_stale(db_engine, monkeypatch):
    """With no freshness data, all requested sources should be stale."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import get_stale_sources
    stale = get_stale_sources("AAPL", sources=["consensus", "price", "technical"])
    assert set(stale) == {"consensus", "price", "technical"}


def test_get_stale_sources_partial(db_engine, monkeypatch):
    """Only unfresh sources should be returned as stale."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from app.engines.symbol_priority import mark_refreshed, get_stale_sources
    mark_refreshed("AAPL", "consensus", region="us")
    stale = get_stale_sources("AAPL", sources=["consensus", "price"], region="us")
    assert "price" in stale
    assert "consensus" not in stale


# ---------------------------------------------------------------------------
# get_hot_symbols (fallback path — lifecycle not active in tests)
# ---------------------------------------------------------------------------

def test_get_hot_symbols_includes_holdings(db_engine, monkeypatch):
    """Hot symbols should include all portfolio holdings."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority._is_lifecycle_active", lambda: False)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO portfolio_positions (symbol, user_id, account_id) "
            "VALUES ('AAPL', 'u1', 'a1'), ('MSFT', 'u1', 'a1')"
        ))
        conn.commit()

    from app.engines.symbol_priority import get_hot_symbols
    hot = get_hot_symbols(region="us")
    assert "AAPL" in hot
    assert "MSFT" in hot


def test_get_hot_symbols_includes_active_coverage(db_engine, monkeypatch):
    """Hot symbols should include active_coverage from coverage_universe."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority._is_lifecycle_active", lambda: False)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO coverage_universe (user_id, symbol, tier) "
            "VALUES ('u1', 'GOOG', 'active_coverage')"
        ))
        conn.commit()

    from app.engines.symbol_priority import get_hot_symbols
    hot = get_hot_symbols(region="us")
    assert "GOOG" in hot


def test_get_hot_symbols_empty_db(db_engine, monkeypatch):
    """Empty DB should return empty list."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority._is_lifecycle_active", lambda: False)
    from app.engines.symbol_priority import get_hot_symbols
    assert get_hot_symbols(region="us") == []


def test_get_hot_symbols_disabled(monkeypatch):
    """When SYMBOL_PRIORITY_ENABLED=False, should return empty."""
    monkeypatch.setattr("app.engines.symbol_priority.SYMBOL_PRIORITY_ENABLED", False)
    from app.engines.symbol_priority import get_hot_symbols
    assert get_hot_symbols() == []


# ---------------------------------------------------------------------------
# get_warm_symbols (fallback path)
# ---------------------------------------------------------------------------

def test_get_warm_symbols_excludes_hot(db_engine, monkeypatch):
    """Warm symbols should exclude anything already in hot."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority._is_lifecycle_active", lambda: False)
    with db_engine.connect() as conn:
        # AAPL is in holdings (hot)
        conn.execute(text(
            "INSERT INTO portfolio_positions (symbol, user_id, account_id) "
            "VALUES ('AAPL', 'u1', 'a1')"
        ))
        # AAPL also in watching — should NOT appear in warm
        conn.execute(text(
            "INSERT INTO coverage_universe (user_id, symbol, tier) "
            "VALUES ('u1', 'AAPL', 'watching'), ('u1', 'TSLA', 'watching')"
        ))
        conn.commit()

    from app.engines.symbol_priority import get_warm_symbols
    warm = get_warm_symbols(region="us")
    assert "TSLA" in warm
    assert "AAPL" not in warm


def test_get_warm_symbols_disabled(monkeypatch):
    """When SYMBOL_PRIORITY_ENABLED=False, should return empty."""
    monkeypatch.setattr("app.engines.symbol_priority.SYMBOL_PRIORITY_ENABLED", False)
    from app.engines.symbol_priority import get_warm_symbols
    assert get_warm_symbols() == []


# ---------------------------------------------------------------------------
# get_cold_symbols (fallback path)
# ---------------------------------------------------------------------------

def test_get_cold_symbols_excludes_hot_and_warm(db_engine, monkeypatch):
    """Cold symbols should exclude hot and warm symbols."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority._is_lifecycle_active", lambda: False)
    with db_engine.connect() as conn:
        # AAPL is in holdings (hot)
        conn.execute(text(
            "INSERT INTO portfolio_positions (symbol, user_id, account_id) "
            "VALUES ('AAPL', 'u1', 'a1')"
        ))
        # NVDA, TSLA in screener rankings (cold candidates)
        conn.execute(text(
            "INSERT INTO user_screener_rankings (symbol, user_id, user_rank, user_score, region) "
            "VALUES ('AAPL', 'u1', 1, 90, 'us'), "
            "       ('NVDA', 'u1', 2, 85, 'us'), "
            "       ('TSLA', 'u1', 3, 80, 'us')"
        ))
        conn.commit()

    from app.engines.symbol_priority import get_cold_symbols
    cold = get_cold_symbols(top_n=10, region="us")
    assert "AAPL" not in cold  # hot — excluded
    assert "NVDA" in cold
    assert "TSLA" in cold


def test_get_cold_symbols_respects_top_n(db_engine, monkeypatch):
    """Cold symbols should be capped at top_n."""
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority._is_lifecycle_active", lambda: False)
    with db_engine.connect() as conn:
        for i in range(20):
            conn.execute(text(
                "INSERT INTO user_screener_rankings (symbol, user_id, user_rank, user_score, region) "
                "VALUES (:sym, 'u1', :r, :score, 'us')"
            ), {"sym": f"SYM{i:03d}", "r": i + 1, "score": 100 - i})
        conn.commit()

    from app.engines.symbol_priority import get_cold_symbols
    cold = get_cold_symbols(top_n=5, region="us")
    assert len(cold) == 5
