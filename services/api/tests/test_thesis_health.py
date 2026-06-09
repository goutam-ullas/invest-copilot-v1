"""Tests for thesis_health engine — deterministic thesis-vs-signal scoring."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.thesis_health import compute_thesis_health


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, conviction REAL, "
            "target_range TEXT, checklist_json TEXT, thesis_json TEXT)"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_rankings ("
            "symbol TEXT, analyst_view TEXT, conviction REAL, upside_pct REAL, "
            "target_range TEXT, target_base REAL, target_high REAL, target_low REAL, "
            "run_ts TEXT, region TEXT, user_id TEXT)"
        ))
    return eng


def _seed_thesis(conn, symbol="AAPL", user_id="u1", view="POSITIVE", conviction=70):
    conn.execute(text(
        "INSERT INTO thesis_versions (symbol, user_id, region, version_number, view, conviction, "
        "thesis_json, status, created_at) "
        "VALUES (:sym, :uid, 'us', 1, :view, :conv, :tj, 'active', datetime('now'))"
    ), {"sym": symbol, "uid": user_id, "view": view, "conv": conviction,
        "tj": '{"target_base": 200, "target_high": 250, "target_low": 150}'})


def _seed_earnings_beat(conn, symbol="AAPL"):
    conn.execute(text(
        "INSERT INTO earnings_actuals (symbol, period_end, actual_eps, estimated_eps, surprise_pct, "
        "surprise_dir, reported_at) "
        "VALUES (:sym, '2026-06-30', 2.5, 2.0, 25.0, 'beat', datetime('now'))"
    ), {"sym": symbol})


def _seed_earnings_miss(conn, symbol="AAPL"):
    conn.execute(text(
        "INSERT INTO earnings_actuals (symbol, period_end, actual_eps, estimated_eps, surprise_pct, "
        "surprise_dir, reported_at) "
        "VALUES (:sym, '2026-06-30', 1.5, 2.0, -25.0, 'miss', datetime('now'))"
    ), {"sym": symbol})


def _seed_estimate_revision(conn, symbol="AAPL", direction="up"):
    conn.execute(text(
        "INSERT INTO estimate_revisions (symbol, period_end, eps_est_before, eps_est_after, "
        "revision_pct, direction, revision_date) "
        "VALUES (:sym, '2026-12-31', 2.0, 2.2, 10.0, :dir, date('now'))"
    ), {"sym": symbol, "dir": direction})


def _seed_analyst_ranking(conn, symbol="AAPL", conviction=75):
    conn.execute(text(
        "INSERT INTO analyst_rankings (symbol, analyst_view, conviction, upside_pct, "
        "target_range, run_ts, region, user_id) "
        "VALUES (:sym, 'POSITIVE', :conv, 15.0, "
        "'{\"target_base\": 200, \"target_high\": 250, \"target_low\": 150}', "
        "datetime('now'), 'us', 'system')"
    ), {"sym": symbol, "conv": conviction})


def _seed_analyst_research(conn, symbol="AAPL", view="POSITIVE", conviction=75):
    conn.execute(text(
        "INSERT INTO analyst_research (symbol, view, conviction, run_ts, "
        "model_version, target_range, thesis_json) "
        "VALUES (:sym, :view, :conv, datetime('now'), 'lead_analyst:v1', "
        "'{\"target_base\": 200, \"target_high\": 250, \"target_low\": 150}', "
        "'{\"target_base\": 200}')"
    ), {"sym": symbol, "view": view, "conv": conviction})


def test_empty_symbols(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    result = compute_thesis_health("u1", [])
    assert result == []


def test_no_thesis_no_analyst(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    result = compute_thesis_health("u1", ["AAPL"])
    assert len(result) == 1
    assert result[0]["symbol"] == "AAPL"
    assert result[0]["status"] == "on_track"
    assert result[0]["signals_checked"] == 0


def test_earnings_beat_positive_thesis(db_engine, monkeypatch):
    """Earnings beat + positive thesis → should improve score (on_track or playing_out)."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_thesis(conn, "AAPL", "u1", "POSITIVE", 70)
        _seed_earnings_beat(conn, "AAPL")
        conn.commit()
    result = compute_thesis_health("u1", ["AAPL"])
    assert len(result) == 1
    assert result[0]["status"] in ("on_track", "playing_out")
    assert result[0]["score"] >= 1


def test_earnings_miss_positive_thesis(db_engine, monkeypatch):
    """Earnings miss contradicts positive thesis → should worsen score."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_thesis(conn, "TSLA", "u1", "POSITIVE", 65)
        _seed_earnings_miss(conn, "TSLA")
        conn.commit()
    result = compute_thesis_health("u1", ["TSLA"])
    assert len(result) == 1
    assert result[0]["status"] in ("watch", "threatened")
    assert result[0]["score"] <= 0


def test_multiple_positive_signals_playing_out(db_engine, monkeypatch):
    """Multiple aligned signals → should reach playing_out."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_thesis(conn, "NVDA", "u1", "POSITIVE", 80)
        _seed_earnings_beat(conn, "NVDA")
        _seed_estimate_revision(conn, "NVDA", "up")
        conn.commit()
    result = compute_thesis_health("u1", ["NVDA"])
    assert len(result) == 1
    assert result[0]["status"] in ("on_track", "playing_out")
    assert result[0]["score"] >= 2


def test_multiple_negative_signals_threatened(db_engine, monkeypatch):
    """Multiple opposing signals → should reach threatened."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_thesis(conn, "META", "u1", "POSITIVE", 60)
        _seed_earnings_miss(conn, "META")
        _seed_estimate_revision(conn, "META", "down")
        conn.commit()
    result = compute_thesis_health("u1", ["META"])
    assert len(result) == 1
    assert result[0]["status"] == "threatened"
    assert result[0]["score"] <= -2


def test_fallback_to_analyst_research(db_engine, monkeypatch):
    """No thesis_versions → falls back to analyst_research (Lead Analyst) as thesis source."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_analyst_research(conn, "GOOGL", "POSITIVE", 80)
        _seed_earnings_beat(conn, "GOOGL")
        conn.commit()
    result = compute_thesis_health("u1", ["GOOGL"])
    assert len(result) == 1
    assert result[0]["symbol"] == "GOOGL"
    assert result[0]["score"] >= 1


def test_fallback_to_analyst_rankings(db_engine, monkeypatch):
    """No thesis_versions or analyst_research → falls back to analyst_rankings."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_analyst_ranking(conn, "AMZN", 80)
        _seed_earnings_beat(conn, "AMZN")
        conn.commit()
    result = compute_thesis_health("u1", ["AMZN"])
    assert len(result) == 1
    assert result[0]["symbol"] == "AMZN"
    assert result[0]["score"] >= 1


def test_conviction_delta(db_engine, monkeypatch):
    """Conviction delta = current LA conviction - thesis conviction."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_thesis(conn, "MSFT", "u1", "POSITIVE", 70)
        # Seed analyst_research with higher conviction
        conn.execute(text(
            "INSERT INTO analyst_research (symbol, view, conviction, run_ts, "
            "model_version) "
            "VALUES ('MSFT', 'POSITIVE', 85, datetime('now'), 'lead_analyst:v1')"
        ))
        conn.commit()
    result = compute_thesis_health("u1", ["MSFT"])
    assert len(result) == 1
    assert result[0]["conviction_delta"] == 15


def test_multiple_symbols(db_engine, monkeypatch):
    """Multiple symbols are scored independently."""
    monkeypatch.setattr("app.engines.thesis_health.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_thesis(conn, "AAPL", "u1", "POSITIVE", 70)
        _seed_thesis(conn, "TSLA", "u1", "POSITIVE", 65)
        _seed_earnings_beat(conn, "AAPL")
        _seed_earnings_miss(conn, "TSLA")
        conn.commit()
    result = compute_thesis_health("u1", ["AAPL", "TSLA"])
    assert len(result) == 2
    aapl = next(r for r in result if r["symbol"] == "AAPL")
    tsla = next(r for r in result if r["symbol"] == "TSLA")
    assert aapl["score"] > tsla["score"]


def test_disabled_returns_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.thesis_health.THESIS_HEALTH_ENABLED", False)
    result = compute_thesis_health("u1", ["AAPL"])
    assert result == []
