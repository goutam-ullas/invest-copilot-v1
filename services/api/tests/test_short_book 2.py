"""
Tests for Phase 7C: Short Book
Run: ./scripts/test_local.sh tests/test_short_book.py -v
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.short_book import get_short_candidates, generate_short_ideas


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_screen_results(conn) -> None:
    """Create screen_results table (not in migrations — created dynamically by screener)."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_results (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            run_ts     TEXT,
            region     TEXT NOT NULL DEFAULT 'us',
            symbol     TEXT NOT NULL,
            name       TEXT,
            sector     TEXT,
            market_cap REAL,
            price      REAL,
            score_growth    REAL,
            score_momentum  REAL,
            score_quality   REAL,
            score_value     REAL,
            score_risk      REAL,
            score_total     REAL,
            rank            INTEGER
        )
    """))
    conn.commit()


def _insert_screener_row(conn, symbol, score_quality=0.0, score_growth=0.0,
                          score_momentum=0.0, score_value=0.0, score_risk=0.0,
                          market_cap=5_000_000_000, run_ts="2026-02-28T00:00:00"):
    conn.execute(text("""
        INSERT INTO screen_results (run_ts, region, symbol, market_cap,
            score_quality, score_growth, score_momentum, score_value, score_risk)
        VALUES (:run_ts, 'us', :sym, :mcap, :sq, :sg, :sm, :sv, :sr)
    """), {
        "run_ts": run_ts, "sym": symbol, "mcap": market_cap,
        "sq": score_quality, "sg": score_growth, "sm": score_momentum,
        "sv": score_value, "sr": score_risk,
    })
    conn.commit()


def _insert_forensic(conn, symbol, beneish_flag=False, piotroski_f=5.0, accruals_ratio=0.02):
    conn.execute(text("""
        INSERT INTO forensic_signals (symbol, region, run_ts, beneish_flag, piotroski_f, accruals_ratio)
        VALUES (:sym, 'us', '2026-02-28T00:00:00', :bf, :pf, :ar)
    """), {
        "sym": symbol, "bf": 1 if beneish_flag else 0,
        "pf": piotroski_f, "ar": accruals_ratio,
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
        _create_screen_results(conn)
    return eng


# ---------------------------------------------------------------------------
# Test 1: Short mode inverts quality — low-quality stocks rank first
# ---------------------------------------------------------------------------

def test_screener_short_mode_inverts_quality(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # HIGH quality stock (should rank low as short candidate)
        _insert_screener_row(conn, "HIGH_Q", score_quality=2.0, score_growth=1.5,
                             score_momentum=1.0, score_value=0.5, score_risk=0.2)
        # LOW quality stock (should rank high as short candidate)
        _insert_screener_row(conn, "LOW_Q", score_quality=-2.0, score_growth=-1.5,
                             score_momentum=-1.0, score_value=-0.5, score_risk=1.5)

    candidates = get_short_candidates(region="us", top_n=10)
    assert len(candidates) >= 2

    symbols = [c["symbol"] for c in candidates]
    # Low quality should come before high quality
    assert symbols.index("LOW_Q") < symbols.index("HIGH_Q"), (
        f"LOW_Q should rank higher than HIGH_Q in short mode; got order: {symbols}"
    )


# ---------------------------------------------------------------------------
# Test 2: Beneish-flagged symbol scores higher
# ---------------------------------------------------------------------------

def test_screener_short_mode_beneish_flagged_scores_higher(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Two similar stocks, one with beneish flag
        _insert_screener_row(conn, "CLEAN", score_quality=-0.5)
        _insert_screener_row(conn, "BENSH", score_quality=-0.5)
        _insert_forensic(conn, "BENSH", beneish_flag=True, piotroski_f=3.0)

    candidates = get_short_candidates(region="us", top_n=10)
    by_symbol = {c["symbol"]: c for c in candidates}

    assert "BENSH" in by_symbol
    assert "CLEAN" in by_symbol
    assert by_symbol["BENSH"]["short_score"] > by_symbol["CLEAN"]["short_score"], (
        "Beneish-flagged symbol should have higher short_score"
    )


# ---------------------------------------------------------------------------
# Test 3: Small-cap excluded from short candidates
# ---------------------------------------------------------------------------

def test_screener_short_mode_excludes_small_cap(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Below 500M threshold — should be excluded
        _insert_screener_row(conn, "TINY", market_cap=100_000_000,
                             score_quality=-2.0, score_momentum=-2.0)
        # Above threshold
        _insert_screener_row(conn, "LARGE", market_cap=5_000_000_000,
                             score_quality=-1.5, score_momentum=-1.5)

    candidates = get_short_candidates(region="us", top_n=10, min_market_cap=500_000_000)
    symbols = [c["symbol"] for c in candidates]

    assert "TINY" not in symbols, "Sub-500M market cap should be excluded"
    assert "LARGE" in symbols


# ---------------------------------------------------------------------------
# Test 4: All returned candidates are above min market cap threshold
# ---------------------------------------------------------------------------

def test_screener_short_mode_requires_min_market_cap(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    min_cap = 500_000_000

    with db_engine.connect() as conn:
        for i, mcap in enumerate([200_000_000, 400_000_000, 1_000_000_000, 2_000_000_000]):
            _insert_screener_row(conn, f"SYM{i}", market_cap=mcap, score_quality=-1.0)

    candidates = get_short_candidates(region="us", top_n=10, min_market_cap=min_cap)
    for c in candidates:
        assert c["market_cap"] > min_cap, (
            f"{c['symbol']} with market_cap={c['market_cap']} should be filtered out"
        )


# ---------------------------------------------------------------------------
# Test 5: Empty candidates returns count=0, no crash
# ---------------------------------------------------------------------------

def test_generate_short_ideas_empty_candidates(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    # screen_results is empty — no candidates
    result = generate_short_ideas(user_id="test_user", account_id="test_us", region="us")
    assert result["ok"] is True
    assert result["count"] == 0
    assert result.get("recommendations") == [] or result.get("recommendations") is None


# ---------------------------------------------------------------------------
# Test 6: Generated short rec has action='SELL' and is_short=True
# ---------------------------------------------------------------------------

def test_short_recommendation_action_is_sell(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _insert_screener_row(conn, "AAPL", score_quality=-1.5, score_momentum=-1.0,
                             market_cap=3_000_000_000_000)

    result = generate_short_ideas(user_id="test_user", account_id="test_us", region="us")
    assert result["ok"] is True
    assert result["count"] > 0

    recs = result["recommendations"]
    assert len(recs) > 0

    for rec in recs:
        assert rec["action"] == "SELL", f"Expected SELL, got {rec['action']}"
        assert rec.get("is_short") is True, "Missing is_short=True"


# ---------------------------------------------------------------------------
# Test 7: SHORT_BOOK_ENABLED=False → skipped=True
# ---------------------------------------------------------------------------

def test_short_book_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.short_book.SHORT_BOOK_ENABLED", False)

    result = generate_short_ideas(user_id="test_user", account_id="test_us", region="us")
    assert result.get("skipped") is True
    assert result.get("reason") == "feature_disabled"


# ---------------------------------------------------------------------------
# Test 8: short-ideas endpoint returns 200
# ---------------------------------------------------------------------------

def test_short_ideas_endpoint_returns_200(db_engine, monkeypatch):
    import os
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr("app.engines.short_book.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _insert_screener_row(conn, "MSFT", score_quality=-1.0, score_momentum=-0.8,
                             market_cap=2_000_000_000_000)

    # Pass the service API key so auth middleware accepts the request
    api_key = os.getenv("SERVICE_API_KEY", "")
    client = TestClient(app)
    response = client.get(
        "/engines/analyst/short-ideas?region=us&top_n=5",
        headers={"X-API-Key": api_key},
    )
    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    body = response.json()
    assert body.get("ok") is True
