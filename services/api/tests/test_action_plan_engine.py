"""Tests for action_plan + portfolio_ideas engines."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.action_plan import generate_action_plan
from app.engines.portfolio_ideas import generate_portfolio_ideas


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_portfolio(eng, user_id="u1"):
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_value) "
            "VALUES ('a1', 'AAPL', :uid, 100, 150, 25000), "
            "       ('a1', 'MSFT', :uid, 50, 300, 20000), "
            "       ('a1', 'NVDA', :uid, 200, 100, 55000)"
        ), {"uid": user_id})
        conn.commit()


def _seed_rankings(eng):
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                symbol TEXT, run_ts TEXT, analyst_view TEXT,
                conviction INTEGER, upside_pct REAL,
                region TEXT DEFAULT 'us', user_id TEXT DEFAULT 'default'
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                symbol TEXT, rank INTEGER, region TEXT DEFAULT 'us',
                sector TEXT, market_cap REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS forensic_signals (
                symbol TEXT, run_ts TEXT, beneish_flag TEXT, piotroski_f INTEGER
            )
        """))
        conn.commit()
        conn.execute(text(
            "INSERT INTO analyst_rankings (symbol, run_ts, analyst_view, conviction, upside_pct, region, user_id) VALUES "
            "('AAPL', '2026-03-23T12:00:00', 'NEUTRAL', 60, 0.05, 'us', 'default'), "
            "('MSFT', '2026-03-23T12:00:00', 'POSITIVE', 70, 0.15, 'us', 'default'), "
            "('NVDA', '2026-03-23T12:00:00', 'NEGATIVE', 40, -0.10, 'us', 'default'), "
            "('TRV', '2026-03-23T12:00:00', 'POSITIVE', 65, 0.28, 'us', 'default')"
        ))
        conn.commit()


# ── Action Plan Tests ─────────────────────────────────────────

def test_action_plan_no_portfolio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_plan.get_engine", lambda: db_engine)
    result = generate_action_plan("unknown_user")
    assert result["ok"] is True
    assert result.get("message", "").startswith("No portfolio")


def test_action_plan_with_portfolio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_plan.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_ideas.get_engine", lambda: db_engine)
    _seed_portfolio(db_engine)
    _seed_rankings(db_engine)
    result = generate_action_plan("u1")
    assert result["ok"] is True
    assert "diagnosis" in result
    assert "actions" in result
    assert "trim" in result["actions"]
    assert "add" in result["actions"]
    assert "hold" in result["actions"]


def test_action_plan_identifies_concentration(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_plan.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_ideas.get_engine", lambda: db_engine)
    _seed_portfolio(db_engine)  # NVDA is 55% = over concentrated
    _seed_rankings(db_engine)
    result = generate_action_plan("u1")
    trims = result["actions"]["trim"]
    # NVDA should be flagged for trim (55% weight > 15% threshold + NEGATIVE view)
    nvda_trims = [t for t in trims if t["symbol"] == "NVDA"]
    assert len(nvda_trims) > 0
    assert any("concentrated" in r.lower() or "negative" in r.lower() for r in nvda_trims[0]["reasons"])


def test_action_plan_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_plan.ACTION_PLAN_ENABLED", False)
    result = generate_action_plan("u1")
    assert result.get("skipped") is True


# ── Portfolio Ideas Tests ─────────────────────────────────────

def test_portfolio_ideas_no_portfolio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_ideas.get_engine", lambda: db_engine)
    _seed_rankings(db_engine)
    result = generate_portfolio_ideas("unknown_user")
    # Falls back to generic ideas
    assert result["ok"] is True


def test_portfolio_ideas_with_portfolio(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_ideas.get_engine", lambda: db_engine)
    _seed_portfolio(db_engine)
    _seed_rankings(db_engine)
    result = generate_portfolio_ideas("u1")
    assert result["ok"] is True
    # TRV is POSITIVE and not held — should appear as idea
    ideas = result.get("ideas", [])
    trv_ideas = [i for i in ideas if i["symbol"] == "TRV"]
    assert len(trv_ideas) > 0


def test_portfolio_ideas_excludes_held(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_ideas.get_engine", lambda: db_engine)
    _seed_portfolio(db_engine)
    _seed_rankings(db_engine)
    result = generate_portfolio_ideas("u1")
    held = {"AAPL", "MSFT", "NVDA"}
    for idea in result.get("ideas", []):
        assert idea["symbol"] not in held, f"Held symbol {idea['symbol']} should not appear in ideas"


def test_portfolio_ideas_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_ideas.PORTFOLIO_IDEAS_ENABLED", False)
    result = generate_portfolio_ideas("u1")
    assert result.get("skipped") is True
