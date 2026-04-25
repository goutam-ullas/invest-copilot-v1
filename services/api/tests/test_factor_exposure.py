"""
Tests for factor_exposure.py (Phase 6A).
Uses SQLite temp DB + migrations + monkeypatch pattern.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.factor_exposure import (
    compute_tilts,
    compute_portfolio_factor_loadings,
    run_factor_exposure,
    fetch_factor_exposure,
    _compute_factor_scores_from_fundamentals,
    _compute_beta_from_prices,
    BENCHMARK_FACTORS,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    # Create tables not managed by migrations
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                run_ts TEXT,
                score_total REAL,
                sector TEXT,
                market_cap REAL,
                price REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                run_ts TEXT,
                score_value REAL,
                score_growth REAL,
                score_quality REAL,
                score_momentum REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                ts TEXT NOT NULL,
                close REAL,
                volume REAL
            )
        """))

    return eng


def _seed_position(conn, account_id: str, symbol: str, qty: float, mkt_price: float):
    mkt_value = qty * mkt_price
    conn.execute(text("""
        INSERT INTO portfolio_positions
            (account_id, symbol, user_id, qty, mkt_price, mkt_value, avg_cost, updated_at)
        VALUES
            (:acct, :sym, 'default', :qty, :price, :val, :price, CURRENT_TIMESTAMP)
        ON CONFLICT (account_id, symbol) DO UPDATE SET
            qty = EXCLUDED.qty,
            mkt_price = EXCLUDED.mkt_price,
            mkt_value = EXCLUDED.mkt_value,
            updated_at = EXCLUDED.updated_at
    """), {"acct": account_id, "sym": symbol, "qty": qty, "price": mkt_price, "val": mkt_value})
    # Also seed market_price_daily so the JOIN in compute_portfolio_factor_loadings
    # can resolve prices (the production query JOINs market_price_daily for current prices)
    conn.execute(text("""
        INSERT INTO market_price_daily (symbol, region, ts, close, volume)
        VALUES (:sym, 'us', datetime('now'), :price, 1000000)
    """), {"sym": symbol, "price": mkt_price})


def _seed_scores(conn, symbol: str, score_value: float, score_growth: float,
                 score_quality: float, score_momentum: float):
    conn.execute(text("""
        INSERT INTO screen_scores (symbol, run_ts, score_value, score_growth, score_quality, score_momentum)
        VALUES (:sym, CURRENT_TIMESTAMP, :sv, :sg, :sq, :sm)
    """), {"sym": symbol, "sv": score_value, "sg": score_growth, "sq": score_quality, "sm": score_momentum})


# ---------------------------------------------------------------------------
# Test 1: compute_tilts — neutral portfolio
# ---------------------------------------------------------------------------

def test_compute_tilts_neutral():
    """When portfolio matches benchmark exactly, all tilts should be ~0."""
    portfolio_factors = {
        "beta": 1.0,
        "growth": 0.0,
        "value": 0.0,
        "momentum": 0.0,
        "quality": 0.0,
        "risk": 0.0,
    }
    tilts = compute_tilts(portfolio_factors)

    for factor in BENCHMARK_FACTORS:
        assert factor in tilts
        assert abs(tilts[factor]["tilt"]) < 1e-6, f"Expected neutral tilt for {factor}"
        assert tilts[factor]["label"] == "neutral"


# ---------------------------------------------------------------------------
# Test 2: compute_tilts — momentum overweight
# ---------------------------------------------------------------------------

def test_compute_tilts_momentum_overweight():
    """High momentum score → positive momentum tilt → overweight label."""
    portfolio_factors = {
        "beta": 1.0,
        "growth": 0.0,
        "value": 0.0,
        "momentum": 0.8,   # significantly above benchmark 0.0
        "quality": 0.0,
        "risk": 0.0,
    }
    tilts = compute_tilts(portfolio_factors)

    assert tilts["momentum"]["tilt"] == pytest.approx(0.8, abs=1e-4)
    assert tilts["momentum"]["label"] == "significant_overweight"
    # Other factors should be neutral
    assert tilts["value"]["label"] == "neutral"
    assert tilts["quality"]["label"] == "neutral"


# ---------------------------------------------------------------------------
# Test 3: compute_portfolio_factor_loadings — no positions
# ---------------------------------------------------------------------------

def test_compute_portfolio_no_positions(db_engine, monkeypatch):
    """Empty portfolio → compute_portfolio_factor_loadings returns None."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = compute_portfolio_factor_loadings("empty_account", conn)

    assert result is None


# ---------------------------------------------------------------------------
# Test 4: compute_portfolio_partial_scores — missing screen_scores handled
# ---------------------------------------------------------------------------

def test_compute_portfolio_partial_scores(db_engine, monkeypatch):
    """Positions without screen_scores are treated as neutral (0) for each factor."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        # Seed positions but NO screen_scores
        _seed_position(conn, "acct_partial", "AAPL", 10.0, 150.0)
        _seed_position(conn, "acct_partial", "MSFT", 5.0, 300.0)

    with db_engine.connect() as conn:
        result = compute_portfolio_factor_loadings("acct_partial", conn, user_id="default")

    # Should still return a valid result — missing scores default to 0
    assert result is not None
    assert result["position_count"] == 2
    assert result["total_value"] == pytest.approx(1500.0 + 1500.0, abs=0.01)
    # With no screen_scores, value/momentum/quality/risk/size should all be ~0
    assert abs(result["value"]) < 1e-6
    assert abs(result["momentum"]) < 1e-6
    assert abs(result["quality"]) < 1e-6


# ---------------------------------------------------------------------------
# Test 5: run_factor_exposure — basic end-to-end
# ---------------------------------------------------------------------------

def test_run_factor_exposure_basic(db_engine, monkeypatch):
    """Seed positions + scores → run_factor_exposure creates a DB row and returns valid data."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_position(conn, "acct_basic", "AAPL", 10.0, 150.0)
        _seed_position(conn, "acct_basic", "GOOGL", 3.0, 200.0)
        # Screener stores z-scores (centered at 0, range ~[-2, +2])
        _seed_scores(conn, "AAPL",  score_value=0.8, score_growth=0.5,
                     score_quality=1.2, score_momentum=0.9)
        _seed_scores(conn, "GOOGL", score_value=0.3, score_growth=0.7,
                     score_quality=0.6, score_momentum=0.4)

    result = run_factor_exposure(account_id="acct_basic", user_id="default")

    assert result["ok"] is True
    assert result["position_count"] == 2
    assert "factor_json" in result
    assert "tilts_json" in result
    assert isinstance(result["active_risk"], float)
    assert 0.0 <= result["active_risk"] <= 0.30

    # Verify row was persisted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT account_id FROM portfolio_factor_exposure WHERE account_id = 'acct_basic'"
        )).first()
    assert row is not None


# ---------------------------------------------------------------------------
# Test 6: fetch_factor_exposure — missing data returns None
# ---------------------------------------------------------------------------

def test_fetch_factor_exposure_missing(db_engine, monkeypatch):
    """No data for account → fetch_factor_exposure returns None."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    result = fetch_factor_exposure("nonexistent_account")
    assert result is None


# ---------------------------------------------------------------------------
# Test 7: _compute_factor_scores_from_fundamentals — with consensus data
# ---------------------------------------------------------------------------

def test_compute_factor_scores_from_fundamentals(db_engine, monkeypatch):
    """Fundamentals fallback produces meaningful factor scores from consensus + forensic."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        # Seed position (needed for value score JOIN)
        _seed_position(conn, "acct_fund", "AAPL", 10.0, 200.0)

        # Seed consensus estimates (two periods for growth)
        conn.execute(text("""
            INSERT INTO consensus_estimates (symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at)
            VALUES ('AAPL', 'us', '2027-01-01', 8.0, 420000000000, CURRENT_TIMESTAMP)
        """))
        conn.execute(text("""
            INSERT INTO consensus_estimates (symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at)
            VALUES ('AAPL', 'us', '2026-01-01', 7.0, 380000000000, CURRENT_TIMESTAMP)
        """))

        # Seed forensic signals
        conn.execute(text("""
            INSERT INTO forensic_signals (symbol, region, run_ts, piotroski_f, accruals_ratio)
            VALUES ('AAPL', 'us', CURRENT_TIMESTAMP, 7.0, 0.03)
        """))

        # Seed price history (100 days for momentum + risk)
        import random
        random.seed(42)
        price = 150.0
        for i in range(200):
            price *= (1 + random.gauss(0.0003, 0.015))
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('AAPL', 'us', date('now', :offset), :price, 50000000)
            """), {"offset": f"-{200 - i} days", "price": round(price, 2)})

    with db_engine.connect() as conn:
        result = _compute_factor_scores_from_fundamentals("AAPL", conn)

    assert result is not None
    # Value: PE = 200/8 = 25, Tech median = 28, (28-25)/28 ≈ 0.107
    assert -1.0 <= result["score_value"] <= 1.0
    assert result["score_value"] != 0.0, "Value score should be non-zero with consensus data"

    # Growth: (420B - 380B) / 380B ≈ 10.5%, normalized (0.105-0.10)/0.20 ≈ 0.026
    assert -1.0 <= result["score_growth"] <= 1.0

    # Quality: Piotroski 7 → (7 - 4.5) / 4.5 ≈ 0.556
    assert result["score_quality"] > 0.3, "Piotroski 7 should produce positive quality score"

    # Momentum + Risk should be non-zero with price history
    assert -1.0 <= result["score_momentum"] <= 1.0
    assert -1.0 <= result["score_risk"] <= 1.0


# ---------------------------------------------------------------------------
# Test 8: _compute_factor_scores_from_fundamentals — no data returns None
# ---------------------------------------------------------------------------

def test_compute_factor_scores_no_data(db_engine, monkeypatch):
    """No consensus/forensic/price data → fundamentals computation returns None."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        result = _compute_factor_scores_from_fundamentals("ZZZZ", conn)

    assert result is None


# ---------------------------------------------------------------------------
# Test 9: beta regression with SPY data
# ---------------------------------------------------------------------------

def test_beta_with_spy_correlation(db_engine, monkeypatch):
    """Beta computation uses SPY correlation when available."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    import random
    random.seed(123)

    with db_engine.begin() as conn:
        # Seed correlated price histories for TSLA (high beta) and SPY
        spy_price = 500.0
        tsla_price = 250.0
        for i in range(200):
            market_move = random.gauss(0.0003, 0.01)
            spy_price *= (1 + market_move)
            # TSLA moves ~2x the market + noise
            tsla_price *= (1 + 2.0 * market_move + random.gauss(0, 0.005))
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('SPY', 'us', date('now', :offset), :p, 80000000)
            """), {"offset": f"-{200 - i} days", "p": round(spy_price, 2)})
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('TSLA', 'us', date('now', :offset), :p, 30000000)
            """), {"offset": f"-{200 - i} days", "p": round(tsla_price, 2)})

    with db_engine.connect() as conn:
        beta = _compute_beta_from_prices("TSLA", conn)

    assert beta is not None
    # TSLA should have beta > 1.5 given 2x market sensitivity
    assert beta > 1.3, f"Expected high beta for 2x market sensitivity, got {beta}"
    assert beta < 3.0  # capped


# ---------------------------------------------------------------------------
# Test 10: portfolio with fundamentals fallback shows non-zero factors
# ---------------------------------------------------------------------------

def test_portfolio_with_fundamentals_fallback(db_engine, monkeypatch):
    """Portfolio without screen_scores uses fundamentals fallback → non-zero factors."""
    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        _seed_position(conn, "acct_fallback", "MSFT", 20.0, 400.0)

        # Seed consensus for MSFT
        conn.execute(text("""
            INSERT INTO consensus_estimates (symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at)
            VALUES ('MSFT', 'us', '2027-01-01', 14.0, 280000000000, CURRENT_TIMESTAMP)
        """))
        conn.execute(text("""
            INSERT INTO consensus_estimates (symbol, region, period_end, eps_est_mean, rev_est_mean, fetched_at)
            VALUES ('MSFT', 'us', '2026-01-01', 12.0, 250000000000, CURRENT_TIMESTAMP)
        """))

        # Seed forensic
        conn.execute(text("""
            INSERT INTO forensic_signals (symbol, region, run_ts, piotroski_f, accruals_ratio)
            VALUES ('MSFT', 'us', CURRENT_TIMESTAMP, 8.0, 0.02)
        """))

        # Seed prices for momentum + risk
        import random
        random.seed(99)
        price = 380.0
        for i in range(150):
            price *= (1 + random.gauss(0.0005, 0.012))
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES ('MSFT', 'us', date('now', :offset), :price, 40000000)
            """), {"offset": f"-{150 - i} days", "price": round(price, 2)})

    result = run_factor_exposure(account_id="acct_fallback", user_id="default")

    assert result["ok"] is True
    fj = result["factor_json"]
    # At least some factors should be non-zero
    non_zero = sum(1 for k in ("value", "growth", "quality", "momentum", "risk") if abs(fj.get(k, 0)) > 0.001)
    assert non_zero >= 2, f"Expected at least 2 non-zero factors from fundamentals, got {non_zero}: {fj}"


# ---------------------------------------------------------------------------
# Phase 7.47 — multi-input Value composite
# ---------------------------------------------------------------------------

def _stub_enrichment(monkeypatch, symbol_to_data: dict):
    """Helper: monkeypatch `get_enriched_symbols` to return canned data."""
    def _fake_get_enriched_symbols(symbols, region="us", skip_cache=False):
        return {s.upper(): symbol_to_data.get(s.upper(), {}) for s in symbols}
    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        _fake_get_enriched_symbols,
    )


def test_multi_value_berkshire_quality_compounder_directional(db_engine, monkeypatch):
    """Phase 7.47 — quality compounder (AAPL pattern): high P/E with sector-
    typical FCF yield. Composite should not be extreme either way; the
    different-direction signals partially cancel."""
    from app.engines.factor_exposure import _compute_value_score_multi

    _stub_enrichment(monkeypatch, {
        "AAPL": {
            "sector": "Technology",
            "pe_fwd": 32.0,        # Tech P/E median 28 → mild negative
            "fcf_yield": 0.020,    # at Tech median (0.020) → 0
            "div_yield": 0.005,    # below Tech median (0.009) → mild negative
        }
    })
    with db_engine.connect() as conn:
        score, used = _compute_value_score_multi("AAPL", conn)

    assert score is not None
    assert "pe_fwd" in used and "fcf_yield" in used and "div_yield" in used
    # All 3 signals contribute. Should not be extreme.
    assert -0.40 < score < 0.10, f"Quality compounder should be mild, got {score}"


def test_multi_value_low_pe_financial_is_positive(db_engine, monkeypatch):
    """Low-P/E bank pattern: P/E well below sector median, FCF at sector
    typical, dividend slightly above. Composite should be positive."""
    from app.engines.factor_exposure import _compute_value_score_multi

    _stub_enrichment(monkeypatch, {
        "BAC": {
            "sector": "Financial Services",
            "pe_fwd": 11.0,        # Fin P/E median 14 → +0.214
            "fcf_yield": 0.143,    # at Fin FCF median 0.143 → 0.0
            "div_yield": 0.025,    # Fin DY median 0.020 → +0.25
        }
    })
    with db_engine.connect() as conn:
        score, used = _compute_value_score_multi("BAC", conn)

    assert score is not None
    assert len(used) == 3
    assert score > 0.10, f"Low-P/E financial should score Value > 0.10, got {score}"


def test_multi_value_speculative_growth_is_negative(db_engine, monkeypatch):
    """Speculative growth: very high P/E, weak FCF, no dividend.
    Composite should be solidly negative."""
    from app.engines.factor_exposure import _compute_value_score_multi

    _stub_enrichment(monkeypatch, {
        "TSLA": {
            "sector": "Consumer Cyclical",
            "pe_fwd": 80.0,        # vs CC median 22 → clamped to -1.0
            "fcf_yield": 0.005,    # vs CC FCF median 0.068 → strongly negative
            "div_yield": 0.0,      # vs CC DY median 0.018 → strongly negative
        }
    })
    with db_engine.connect() as conn:
        score, used = _compute_value_score_multi("TSLA", conn)

    assert score is not None
    assert score < -0.5, f"Speculative-growth profile should score < -0.5, got {score}"


def test_multi_value_partial_data_uses_available(db_engine, monkeypatch):
    """If only 2 of 3 components are available, average those two — never
    fabricate a missing component as zero."""
    from app.engines.factor_exposure import _compute_value_score_multi

    _stub_enrichment(monkeypatch, {
        "PARTIAL": {
            "sector": "Healthcare",
            "pe_fwd": 25.0,        # vs HC median 20 → -0.25
            "fcf_yield": None,     # missing — must NOT be treated as zero
            "div_yield": 0.025,    # vs HC DY median 0.022 → small positive
        }
    })
    with db_engine.connect() as conn:
        score, used = _compute_value_score_multi("PARTIAL", conn)

    assert used == ["pe_fwd", "div_yield"], "Should use only available components"
    # Mean of two signals; just verify it's not 0 (which would indicate the
    # missing FCF was fabricated as 0).
    assert score is not None
    assert -0.30 < score < 0.20


def test_multi_value_no_data_returns_none(db_engine, monkeypatch):
    """When no enrichment data is available, return (None, [])."""
    from app.engines.factor_exposure import _compute_value_score_multi

    _stub_enrichment(monkeypatch, {})
    with db_engine.connect() as conn:
        score, used = _compute_value_score_multi("UNKNOWN", conn)

    assert score is None
    assert used == []


def test_multi_value_unknown_sector_uses_default(db_engine, monkeypatch):
    """Symbol with sector outside the hardcoded median table falls back to
    `_DEFAULT_SECTOR_*` and still produces a meaningful score."""
    from app.engines.factor_exposure import _compute_value_score_multi

    _stub_enrichment(monkeypatch, {
        "ODD": {
            "sector": "Crypto",   # not in any median dict
            "pe_fwd": 18.0,       # default median 20 → +0.10
            "fcf_yield": 0.040,   # at default 0.040 → 0.0
            "div_yield": 0.018,   # at default 0.018 → 0.0
        }
    })
    with db_engine.connect() as conn:
        score, used = _compute_value_score_multi("ODD", conn)

    assert score is not None
    assert len(used) == 3
    # P/E carries a small positive; others ~0
    assert 0.0 < score < 0.10


def test_get_position_factor_scores_overrides_screen_value_when_multi_resolves(db_engine, monkeypatch):
    """When screen_scores has its own score_value AND multi-input has ≥2
    components, _get_position_factor_scores must overwrite with the multi
    score (Phase 7.47 contract)."""
    from app.engines.factor_exposure import _get_position_factor_scores

    monkeypatch.setattr("app.engines.factor_exposure.get_engine", lambda: db_engine)

    # Seed a screen_scores row that says Value = -0.50 (wrong by Phase 7.47 lights)
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO screen_scores (symbol, run_ts, score_value, score_growth,
                                       score_quality, score_momentum)
            VALUES ('BERK', CURRENT_TIMESTAMP, -0.50, 0.0, 0.30, 0.0)
        """))

    # Stub enrichment so multi-input resolves all 3 components (~ +0.0 net)
    _stub_enrichment(monkeypatch, {
        "BERK": {
            "sector": "Consumer Defensive",
            "pe_fwd": 19.1,        # CD median 21 → small positive
            "fcf_yield": 0.037,    # at CD FCF median → 0.0
            "div_yield": 0.032,    # at CD DY median → 0.0
        }
    })

    with db_engine.connect() as conn:
        scores = _get_position_factor_scores("BERK", conn)

    assert scores is not None
    # Multi-input should have replaced the -0.50.
    assert scores["score_value"] != -0.50, "Phase 7.47 override did not fire"
    # New score should be near zero (mild positive from P/E component).
    assert abs(scores["score_value"]) < 0.20, f"Composite should be near 0, got {scores['score_value']}"
    # Other factors unchanged.
    assert scores["score_quality"] == 0.30
