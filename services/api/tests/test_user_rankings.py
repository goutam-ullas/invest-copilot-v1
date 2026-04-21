# tests/test_user_rankings.py
"""
Tests for user-specific screener ranking engine (user_rankings.py).
Run: ./scripts/test_local.sh tests/test_user_rankings.py -v
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.user_rankings import (
    compute_user_rankings,
    get_user_analysis_symbols,
    get_user_ranked_list,
    refresh_all_users_rankings,
    _ips_to_methodology,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_screen_scores(conn) -> None:
    """screen_scores is created by the screener, not migrations — create manually for tests."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_scores (
            run_ts         TEXT NOT NULL,
            user_id        TEXT NOT NULL DEFAULT 'default',
            region         TEXT NOT NULL DEFAULT 'us',
            symbol         TEXT NOT NULL,
            rank           INTEGER,
            score_growth   REAL,
            score_value    REAL,
            score_quality  REAL,
            score_momentum REAL,
            score_risk     REAL,
            score_total    REAL,
            PRIMARY KEY (run_ts, user_id, region, symbol)
        )
    """))
    conn.commit()


def _create_screen_results(conn) -> None:
    """screen_results fallback table — also not in migrations."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_results (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            run_ts     TEXT,
            region     TEXT NOT NULL DEFAULT 'us',
            symbol     TEXT NOT NULL,
            rank       INTEGER,
            score_total REAL
        )
    """))
    conn.commit()


def _seed_screen_scores(conn, rows: list[dict]) -> None:
    for r in rows:
        conn.execute(text("""
            INSERT OR REPLACE INTO screen_scores
            (run_ts, user_id, region, symbol, rank, score_growth, score_value,
             score_quality, score_momentum, score_risk)
            VALUES (:run_ts, 'default', :region, :symbol, :rank,
                    :sg, :sv, :sq, :sm, :sr)
        """), {
            "run_ts": r.get("run_ts", "2026-03-01T01:00:00"),
            "region": r.get("region", "us"),
            "symbol": r["symbol"],
            "rank": r.get("rank", 1),
            "sg": r.get("score_growth", 0.0),
            "sv": r.get("score_value", 0.0),
            "sq": r.get("score_quality", 0.0),
            "sm": r.get("score_momentum", 0.0),
            "sr": r.get("score_risk", 0.0),
        })
    conn.commit()


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _create_screen_scores(conn)
        _create_screen_results(conn)
    return eng


# ---------------------------------------------------------------------------
# Test 1: Empty screen_scores → ok=True, count=0
# ---------------------------------------------------------------------------

def test_compute_user_rankings_no_screen_scores(db_engine, monkeypatch):
    """No screen_scores rows → returns ok=True with count=0 (graceful empty)."""
    monkeypatch.setattr("app.engines.user_rankings.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)

    result = compute_user_rankings("test_user", region="us")
    assert result["ok"] is True
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# Test 2: Growth weights → high-growth symbols rank first
# ---------------------------------------------------------------------------

def test_compute_user_rankings_basic(db_engine, monkeypatch):
    """Seed screen_scores; growth methodology ranks the high-growth symbol first."""
    monkeypatch.setattr("app.engines.user_rankings.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_screen_scores(conn, [
            {"symbol": "HIGHG", "score_growth": 2.0, "score_value": 0.5, "score_quality": 0.5,
             "score_momentum": 0.5, "score_risk": 0.2},
            {"symbol": "LOWG",  "score_growth": 0.1, "score_value": 1.5, "score_quality": 1.0,
             "score_momentum": 0.3, "score_risk": 0.1},
        ])
        # Set growth methodology for test user
        conn.execute(text(
            "INSERT INTO analyst_user_profiles (user_id, region, screener_methodology) "
            "VALUES ('test_user', 'us', 'growth')"
        ))
        conn.commit()

    result = compute_user_rankings("test_user", region="us")
    assert result["ok"] is True
    assert result["count"] == 2
    assert result["methodology"] == "growth"

    rows = get_user_ranked_list("test_user", region="us")
    assert rows[0]["symbol"] == "HIGHG"
    assert rows[1]["symbol"] == "LOWG"


# ---------------------------------------------------------------------------
# Test 3: Defensive weights → low-risk (small score_risk) symbols rank first
# ---------------------------------------------------------------------------

def test_compute_user_rankings_defensive_weights(db_engine, monkeypatch):
    """Defensive methodology penalizes high-risk stocks; low-risk ranks higher."""
    monkeypatch.setattr("app.engines.user_rankings.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_screen_scores(conn, [
            {"symbol": "RISKY",  "score_growth": 1.0, "score_value": 1.0, "score_quality": 1.0,
             "score_momentum": 1.0, "score_risk": 3.0},   # high risk → penalised
            {"symbol": "STABLE", "score_growth": 0.5, "score_value": 0.8, "score_quality": 1.2,
             "score_momentum": 0.4, "score_risk": 0.1},   # low risk → preferred
        ])
        conn.execute(text(
            "INSERT INTO analyst_user_profiles (user_id, region, screener_methodology) "
            "VALUES ('def_user', 'us', 'defensive')"
        ))
        conn.commit()

    result = compute_user_rankings("def_user", region="us")
    assert result["ok"] is True
    assert result["methodology"] == "defensive"

    rows = get_user_ranked_list("def_user", region="us")
    assert rows[0]["symbol"] == "STABLE"


# ---------------------------------------------------------------------------
# Tests 4-6: _ips_to_methodology (pure function — no DB needed)
# ---------------------------------------------------------------------------

def test_ips_to_methodology_conservative():
    assert _ips_to_methodology("conservative", 10, None) == "defensive"
    assert _ips_to_methodology("low", None, None) == "defensive"


def test_ips_to_methodology_aggressive_short():
    assert _ips_to_methodology("aggressive", 2, None) == "momentum"
    assert _ips_to_methodology("high", 3, None) == "momentum"
    assert _ips_to_methodology("aggressive", 5, None) == "growth"


def test_ips_to_methodology_goals_income():
    assert _ips_to_methodology(None, None, "retirement income planning") == "defensive"
    assert _ips_to_methodology(None, None, "dividend income") == "defensive"
    assert _ips_to_methodology(None, None, "growth and appreciation") == "growth"
    assert _ips_to_methodology(None, None, "value undervalued stocks") == "value"


def test_ips_to_methodology_jsonb_dict_goals():
    """Phase 7.23a regression — psycopg2 returns JSONB columns as dicts,
    not strings. The keyword-scan step used .lower() directly on the
    value, which crashed with 'dict has no attribute lower'. Fix
    normalizes via json.dumps before lowering. This test pins the
    expected behavior for both dict and list shapes.
    """
    # Dict goals — serialized form contains "growth" keyword → growth.
    assert _ips_to_methodology(None, None, {"objective": "Growth"}) == "growth"
    # Dict with income-adjacent keyword → defensive.
    assert _ips_to_methodology(None, None, {"goal": "retirement income"}) == "defensive"
    # Dict with no recognised keyword → balanced (fallthrough).
    assert _ips_to_methodology(None, None, {"custom": "something else"}) == "balanced"
    # List (edge case — if someone stores goals as a JSON array)
    assert _ips_to_methodology(None, None, ["value investing"]) == "value"
    # Dict risk_profile (defensive — shouldn't happen but shouldn't crash).
    # Serialized to JSON string; doesn't match any exact risk-level literal,
    # so falls through to horizon rules. horizon=None → balanced default.
    assert _ips_to_methodology({"level": "aggressive"}, None, None) == "balanced"
    # horizon 10+ → quality rule fires via horizon fallback
    assert _ips_to_methodology({"level": "aggressive"}, 10, None) == "quality"


# ---------------------------------------------------------------------------
# Test 7: get_user_analysis_symbols includes active_coverage first
# ---------------------------------------------------------------------------

def test_get_user_analysis_symbols_includes_active_coverage(db_engine, monkeypatch):
    """active_coverage symbols always appear in result regardless of screener rank."""
    monkeypatch.setattr("app.engines.user_rankings.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Seed some ranked symbols
        _seed_screen_scores(conn, [
            {"symbol": "AAPL", "score_growth": 1.5, "score_risk": 0.1},
            {"symbol": "MSFT", "score_growth": 1.0, "score_risk": 0.1},
        ])
        # Compute rankings first
    compute_user_rankings("cov_user", region="us")

    # Add NVDA to active_coverage (user override)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO coverage_universe (user_id, symbol, region, tier, added_by) "
            "VALUES ('cov_user', 'NVDA', 'us', 'active_coverage', 'user')"
        ))
        conn.commit()

    symbols = get_user_analysis_symbols("cov_user", region="us", top_n=50)
    assert "NVDA" in symbols
    assert symbols.index("NVDA") == 0  # coverage symbols come first


# ---------------------------------------------------------------------------
# Test 8: get_user_analysis_symbols falls back to screen_results when no rankings
# ---------------------------------------------------------------------------

def test_get_user_analysis_symbols_fallback(db_engine, monkeypatch):
    """When user_screener_rankings is empty, falls back to global screen_results."""
    monkeypatch.setattr("app.engines.user_rankings.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Seed screen_results only (no user_screener_rankings)
        conn.execute(text(
            "INSERT INTO screen_results (run_ts, region, symbol, rank) VALUES "
            "('2026-03-01T01:00:00', 'us', 'SPY', 1), "
            "('2026-03-01T01:00:00', 'us', 'QQQ', 2)"
        ))
        conn.commit()

    symbols = get_user_analysis_symbols("new_user", region="us", top_n=50)
    assert "SPY" in symbols
    assert "QQQ" in symbols


# ---------------------------------------------------------------------------
# Test 9: Orchestrator passes user symbols to list_latest_shared_packets
# ---------------------------------------------------------------------------

def test_run_user_analyst_uses_user_symbols(db_engine, monkeypatch):
    """When user_screener_rankings exist, run_user_analyst filters packets to user symbols."""
    called_with: dict = {}

    def fake_get_user_syms(user_id, region, top_n):
        return ["AAPL", "MSFT"]

    def fake_list_packets(region, limit, symbols=None):
        called_with["symbols"] = symbols
        called_with["called"] = True
        return []  # empty → run_user_analyst returns error, but interaction is verified

    monkeypatch.setattr("app.engines.user_rankings.get_user_analysis_symbols", fake_get_user_syms)
    monkeypatch.setattr(
        "app.engines.user_analyst_orchestrator.list_latest_shared_packets",
        fake_list_packets,
    )
    monkeypatch.setattr("app.engines.user_analyst_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.user_strategy_agent.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)

    from app.engines.user_analyst_orchestrator import run_user_analyst
    result = run_user_analyst(user_id="orch_user", region="us")

    # Verify the orchestrator called list_latest_shared_packets with the user's symbols
    assert called_with.get("called") is True
    assert called_with.get("symbols") == ["AAPL", "MSFT"]
    # run_user_analyst returns error since packets is empty — that's expected
    assert result.get("ok") is False
