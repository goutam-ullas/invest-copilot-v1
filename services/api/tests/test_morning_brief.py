"""Tests for morning_brief engine — daily portfolio intelligence brief assembly."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.morning_brief import (
    generate_morning_brief,
    invalidate_morning_brief,
    record_brief_read,
    _build_portfolio_recap,
    _build_suggested_action,
    _compute_pulse,
)


@pytest.fixture(autouse=True)
def _clear_brief_cache():
    from app.engines.morning_brief import _brief_cache
    _brief_cache.clear()
    yield
    _brief_cache.clear()


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_positions(conn, user_id="u1"):
    """Seed a sample portfolio with 3 positions."""
    for sym, qty, avg_cost, mkt_price in [
        ("AAPL", 10, 150.0, 180.0),
        ("MSFT", 5, 300.0, 350.0),
        ("TSLA", 8, 200.0, 190.0),
    ]:
        conn.execute(text(
            "INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, "
            "mkt_price, region) VALUES ('main', :sym, :uid, :qty, :avg, :mkt, 'us')"
        ), {"sym": sym, "uid": user_id, "qty": qty, "avg": avg_cost, "mkt": mkt_price})


def _seed_prices(conn):
    """Seed 2 days of price data for movers calculation."""
    for sym, today, yesterday in [
        ("AAPL", 180.0, 175.0),
        ("MSFT", 350.0, 345.0),
        ("TSLA", 190.0, 200.0),
        ("SPY", 450.0, 448.0),
    ]:
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
            "VALUES (:sym, 'us', datetime('now'), :today, 1000000)"
        ), {"sym": sym, "today": today})
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
            "VALUES (:sym, 'us', datetime('now', '-1 day'), :yest, 1000000)"
        ), {"sym": sym, "yest": yesterday})


def test_generate_brief_no_positions(db_engine, monkeypatch):
    """No portfolio → empty brief (flag off, the default)."""
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    result = generate_morning_brief("u1")
    assert result["ok"] is True
    assert result.get("empty") is True


def test_generate_brief_no_positions_market_only(db_engine, monkeypatch):
    """No portfolio + BRIEF_MARKET_ONLY_ENABLED → a market-only brief instead of
    the empty state. The market snapshot + note attaches are mocked (best-effort
    helpers); we assert the branch flags the brief market_only, not empty."""
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.morning_brief.BRIEF_MARKET_ONLY_ENABLED", True)
    monkeypatch.setattr("app.engines.morning_brief._attach_market_snapshot", lambda *a, **k: None)
    monkeypatch.setattr("app.engines.morning_brief._attach_market_only_narrative", lambda b: None)
    result = generate_morning_brief("u1")
    assert result["ok"] is True
    assert result.get("market_only") is True
    assert result.get("empty") is False


def test_generate_brief_with_positions(db_engine, monkeypatch):
    """Full brief assembly with positions."""
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn)
        _seed_prices(conn)
        conn.commit()

    # Clear cache before test
    from app.engines.morning_brief import _brief_cache
    _brief_cache.clear()

    result = generate_morning_brief("u1")
    assert result["ok"] is True
    assert "portfolio_recap" in result
    assert "thesis_dashboard" in result
    assert "calendar" in result
    assert "daily_insight" in result
    assert "suggested_action" in result
    assert "pulse" in result
    assert "streak" in result
    assert result["pulse"] in ("strong", "steady", "attention")
    assert result["portfolio_recap"]["position_count"] == 3
    assert result["portfolio_recap"]["total_value"] > 0
    assert result["facts_cadence"] == "daily"
    assert result["facts_as_of"] == result["portfolio_recap"]["market_context"]["last_trading_date"]


def test_portfolio_recap_movers(db_engine, monkeypatch):
    """Top movers include change percentages."""
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn)
        _seed_prices(conn)
        conn.commit()

    with db_engine.connect() as conn:
        recap = _build_portfolio_recap(conn, "u1")

    assert len(recap["top_movers"]) >= 1
    # TSLA had the biggest absolute move (200 → 190 = -5%)
    tsla_mover = next((m for m in recap["top_movers"] if m["symbol"] == "TSLA"), None)
    assert tsla_mover is not None
    assert tsla_mover["change_pct"] < 0


def test_suggested_action_threatened_priority():
    """Threatened thesis takes priority over other actions."""
    dashboard = [
        {"symbol": "AAPL", "status": "on_track"},
        {"symbol": "TSLA", "status": "threatened"},
    ]
    action = _build_suggested_action(dashboard, [], [])
    assert action["action_type"] == "review_thesis"
    assert action["symbol"] == "TSLA"


def test_suggested_action_earnings_second():
    """Upcoming earnings is second priority."""
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dashboard = [{"symbol": "AAPL", "status": "on_track"}]
    calendar = [{"symbol": "MSFT", "event_type": "earnings", "date": today}]
    action = _build_suggested_action(dashboard, calendar, [])
    assert action["action_type"] == "earnings_prep"
    assert action["symbol"] == "MSFT"


def test_pulse_strong():
    """Mostly on_track + small gain → strong."""
    dashboard = [
        {"symbol": "A", "status": "on_track"},
        {"symbol": "B", "status": "on_track"},
        {"symbol": "C", "status": "playing_out"},
    ]
    assert _compute_pulse(dashboard, 0.5, []) == "strong"


def test_pulse_attention():
    """Multiple threatened → attention."""
    dashboard = [
        {"symbol": "A", "status": "threatened"},
        {"symbol": "B", "status": "threatened"},
    ]
    assert _compute_pulse(dashboard, -1.0, []) == "attention"


def test_pulse_big_drop():
    """Big day drop → attention regardless of thesis health."""
    dashboard = [{"symbol": "A", "status": "on_track"}]
    assert _compute_pulse(dashboard, -3.5, []) == "attention"


def test_streak_first_read(db_engine, monkeypatch):
    """First ever brief read → streak = 1 (streak feature must be enabled;
    it's off by default as of 2026-06-14 trust-based engagement)."""
    monkeypatch.setattr("app.engines.morning_brief.MORNING_BRIEF_STREAKS_ENABLED", True)
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    result = record_brief_read("u1")
    assert result["ok"] is True
    assert result["streak"]["current"] == 1


def test_streak_same_day_no_increment(db_engine, monkeypatch):
    """Reading twice same day doesn't increment streak."""
    monkeypatch.setattr("app.engines.morning_brief.MORNING_BRIEF_STREAKS_ENABLED", True)
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    record_brief_read("u1")
    result = record_brief_read("u1")
    assert result["ok"] is True
    assert result["already_read"] is True
    assert result["streak"]["current"] == 1


def test_streak_disabled_by_default_noop(db_engine, monkeypatch):
    """With streaks off (the default), record_brief_read is a no-op that
    returns a zeroed streak — no daily-open habit loop."""
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    result = record_brief_read("u1")
    assert result["ok"] is True
    assert result["streak"]["current"] == 0
    assert result.get("skipped") == "streaks_disabled"


def test_streak_disabled_returns_error(db_engine, monkeypatch):
    """No user_id → error."""
    result = record_brief_read("")
    assert result["ok"] is False


def test_generate_brief_disabled(db_engine, monkeypatch):
    """Feature disabled → skipped."""
    monkeypatch.setattr("app.engines.morning_brief.MORNING_BRIEF_ENABLED", False)
    result = generate_morning_brief("u1")
    assert result["ok"] is True
    assert result["skipped"] is True


def test_generate_brief_caching(db_engine, monkeypatch):
    """Second call returns cached brief."""
    monkeypatch.setattr("app.engines.morning_brief.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn)
        _seed_prices(conn)
        conn.commit()

    from app.engines.morning_brief import _brief_cache
    _brief_cache.clear()

    result1 = generate_morning_brief("u1")
    result2 = generate_morning_brief("u1")
    assert result1["generated_at"] == result2["generated_at"]


def test_invalidate_morning_brief_only_drops_target_user():
    from app.engines.morning_brief import _brief_cache, _cache_set

    _cache_set("u1", {"generated_at": "first"})
    _cache_set("u2", {"generated_at": "second"})

    invalidate_morning_brief("u1")

    assert not any(key[0] == "u1" for key in _brief_cache)
    assert any(key[0] == "u2" for key in _brief_cache)
