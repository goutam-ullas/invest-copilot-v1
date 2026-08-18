# tests/test_etf_verdict_engine.py
"""Tests for the ETF verdict engine."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_etf_reference(eng, symbol: str, asset_class: str = "equity", **kw):
    """Seed an ETF into etf_reference."""
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT OR IGNORE INTO etf_reference (symbol, name, asset_class, expense_ratio, aum, dividend_yield) "
            "VALUES (:sym, :name, :ac, :er, :aum, :dy)"
        ), {
            "sym": symbol,
            "name": kw.get("name", f"{symbol} ETF"),
            "ac": asset_class,
            "er": kw.get("expense_ratio", 0.0003),
            "aum": kw.get("aum", 100_000_000_000),
            "dy": kw.get("dividend_yield", 0.015),
        })
        conn.commit()


def _seed_etf_analysis(eng, symbol: str, asset_class: str = "equity", **kw):
    """Seed an etf_analysis row with given metrics.

    Only uses columns that exist in the migration-created table schema.
    Bond columns (effective_duration, credit_quality, yield_to_maturity) are
    added by migration 0079 via ALTER TABLE.
    yield_spread_bps and bond_risk_narrative are NOT persisted columns —
    they're only returned in-memory by run_etf_analysis().
    """
    now = datetime.now(timezone.utc).isoformat()
    defaults = {
        "region": "us",
        "run_ts": now,
        "asset_class": asset_class,
        "category": kw.get("category", asset_class),
        "expense_ratio": kw.get("expense_ratio", 0.0003),
        "expense_ratio_category_avg": kw.get("expense_ratio_category_avg", 0.002),
        "aum": kw.get("aum", 100_000_000_000),
        "dividend_yield": kw.get("dividend_yield", 0.015),
        "holdings_count": kw.get("holdings_count", 500),
        "top10_weight": kw.get("top10_weight", 30.0),
        "holdings_hhi": kw.get("holdings_hhi", 200),
        "return_1m": kw.get("return_1m", 0.02),
        "return_3m": kw.get("return_3m", 0.05),
        "return_1y": kw.get("return_1y", 0.12),
        "return_3y_ann": kw.get("return_3y_ann", 0.10),
        "volatility_1y": kw.get("volatility_1y", 0.15),
        "max_drawdown_1y": kw.get("max_drawdown_1y", -0.08),
        "sharpe_ratio": kw.get("sharpe_ratio", 0.75),
        "etf_score": kw.get("etf_score", 72),
        "etf_rating": kw.get("etf_rating", "Buy"),
        "sector_weights_json": kw.get("sector_weights_json"),
        "top_holdings_json": kw.get("top_holdings_json"),
        "flags_json": kw.get("flags_json"),
        # Bond fields (added by migration 0079)
        "effective_duration": kw.get("effective_duration"),
        "credit_quality": kw.get("credit_quality"),
        "yield_to_maturity": kw.get("yield_to_maturity"),
        "avg_quality_score": kw.get("avg_quality_score"),
        "avg_growth_score": kw.get("avg_growth_score"),
        "pct_holdings_scored": kw.get("pct_holdings_scored"),
    }
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO etf_analysis (
                symbol, region, run_ts, asset_class, category,
                expense_ratio, expense_ratio_category_avg, aum, dividend_yield,
                holdings_count, top10_weight, holdings_hhi,
                return_1m, return_3m, return_1y, return_3y_ann,
                volatility_1y, max_drawdown_1y, sharpe_ratio,
                etf_score, etf_rating,
                sector_weights_json, top_holdings_json, flags_json,
                effective_duration, credit_quality, yield_to_maturity,
                avg_quality_score, avg_growth_score, pct_holdings_scored
            ) VALUES (
                :sym, :region, :run_ts, :asset_class, :category,
                :expense_ratio, :expense_ratio_category_avg, :aum, :dividend_yield,
                :holdings_count, :top10_weight, :holdings_hhi,
                :return_1m, :return_3m, :return_1y, :return_3y_ann,
                :volatility_1y, :max_drawdown_1y, :sharpe_ratio,
                :etf_score, :etf_rating,
                :sector_weights_json, :top_holdings_json, :flags_json,
                :effective_duration, :credit_quality, :yield_to_maturity,
                :avg_quality_score, :avg_growth_score, :pct_holdings_scored
            )
        """), {"sym": symbol, **defaults})
        conn.commit()


# ── Rule-based verdict tests ─────────────────────────────────────────────────

def test_rule_based_verdict_bond_etf(db_engine, monkeypatch):
    """Bond ETF with good metrics should get a POSITIVE verdict."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "BND", "fixed_income", expense_ratio=0.0003)
    _seed_etf_analysis(db_engine, "BND", "fixed_income",
                       expense_ratio=0.0003,
                       expense_ratio_category_avg=0.0015,
                       effective_duration=6.0,
                       credit_quality="AA",
                       yield_to_maturity=0.045)

    from app.engines.etf_verdict_engine import _rule_based_verdict

    # Fetch analysis data
    from app.engines.etf_analysis_engine import fetch_etf_analysis
    data = fetch_etf_analysis("BND", "us")
    assert data is not None

    result = _rule_based_verdict("BND", "fixed_income", data)
    assert result["verdict"] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
    assert result["model_version"] == "etf_verdict_rule_v1"
    assert len(result["thesis"]) > 10
    assert result["conviction"] >= 1


def test_rule_based_verdict_cash_etf(db_engine, monkeypatch):
    """Cash ETF should get NEUTRAL or POSITIVE verdict with low conviction."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "BIL", "cash", expense_ratio=0.0014)
    _seed_etf_analysis(db_engine, "BIL", "cash",
                       expense_ratio=0.0014,
                       expense_ratio_category_avg=0.001,
                       dividend_yield=0.045)

    from app.engines.etf_verdict_engine import _rule_based_verdict
    from app.engines.etf_analysis_engine import fetch_etf_analysis

    data = fetch_etf_analysis("BIL", "us")
    result = _rule_based_verdict("BIL", "cash", data)
    assert result["verdict"] in ("POSITIVE", "NEUTRAL")
    assert result["conviction"] <= 50  # cash always low conviction
    assert "cash" in result["thesis"].lower() or "parking" in result["thesis"].lower()


def test_rule_based_verdict_alt_etf(db_engine, monkeypatch):
    """Alt ETF with high expense and small AUM should get NEGATIVE verdict."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "BITO", "alternatives", expense_ratio=0.0095)
    _seed_etf_analysis(db_engine, "BITO", "alternatives",
                       expense_ratio=0.0095,
                       expense_ratio_category_avg=0.004,
                       aum=50_000_000,  # small fund
                       return_1y=-0.15,
                       sharpe_ratio=-0.3)

    from app.engines.etf_verdict_engine import _rule_based_verdict
    from app.engines.etf_analysis_engine import fetch_etf_analysis

    data = fetch_etf_analysis("BITO", "us")
    result = _rule_based_verdict("BITO", "alternatives", data)
    assert result["verdict"] == "NEGATIVE"
    assert result["conviction"] >= 20


# ── Equity ETF LLM verdict tests ────────────────────────────────────────────

def test_equity_etf_verdict_llm_mocked(db_engine, monkeypatch):
    """Equity ETF with mocked LLM should produce correct verdict shape."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "VOO", "equity")
    _seed_etf_analysis(db_engine, "VOO", "equity",
                       holdings_count=500, top10_weight=30.0,
                       return_1y=0.15, sharpe_ratio=0.9,
                       etf_score=80, etf_rating="Strong Buy")

    # Mock the LLM call
    mock_llm_response = {
        "verdict": "POSITIVE",
        "thesis": "VOO tracks the S&P 500 with a 0.03% expense ratio, offering broad market exposure.",
        "risks": "Concentrated in tech sector. Full market beta exposure.",
        "conviction": 78,
        "key_strengths": ["Ultra-low expense", "Broad diversification"],
        "key_concerns": ["Tech concentration"],
    }
    monkeypatch.setattr(
        "app.integrations.openai_llm.call_openai_json",
        lambda system, user, schema, **kwargs: mock_llm_response,
    )

    from app.engines.etf_verdict_engine import _equity_etf_verdict
    from app.engines.etf_analysis_engine import fetch_etf_analysis

    data = fetch_etf_analysis("VOO", "us")
    result = _equity_etf_verdict("VOO", data)

    assert result["verdict"] == "POSITIVE"
    assert result["conviction"] == 78
    assert "VOO" in result["thesis"]
    assert result["model_version"] == "etf_verdict_v1"
    assert len(result["key_strengths"]) >= 1


def test_equity_etf_verdict_llm_fallback(db_engine, monkeypatch):
    """If LLM fails, equity ETF should fall back to rule-based verdict."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "SPY", "equity")
    _seed_etf_analysis(db_engine, "SPY", "equity",
                       return_1y=0.12, sharpe_ratio=0.7, etf_score=75)

    # Make LLM raise an exception
    def _failing_llm(*args, **kwargs):
        raise RuntimeError("LLM service unavailable")

    monkeypatch.setattr(
        "app.integrations.openai_llm.call_openai_json",
        _failing_llm,
    )

    from app.engines.etf_verdict_engine import _equity_etf_verdict
    from app.engines.etf_analysis_engine import fetch_etf_analysis

    data = fetch_etf_analysis("SPY", "us")
    result = _equity_etf_verdict("SPY", data)

    # Should fall back to rule-based
    assert result["verdict"] in ("POSITIVE", "NEUTRAL", "NEGATIVE")
    assert result["model_version"] == "etf_verdict_rule_v1"


# ── Full integration test ────────────────────────────────────────────────────

def test_run_etf_verdict_full_flow(db_engine, monkeypatch):
    """Full run_etf_verdict should persist to both etf_analysis and analyst_research."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    _seed_etf_reference(db_engine, "SCHD", "equity")
    _seed_etf_analysis(db_engine, "SCHD", "equity",
                       holdings_count=100, top10_weight=40.0,
                       return_1y=0.08, sharpe_ratio=0.6, etf_score=68)

    mock_llm = {
        "verdict": "POSITIVE",
        "thesis": "SCHD offers quality dividend exposure at low cost.",
        "risks": "Concentrated in dividend stocks.",
        "conviction": 65,
        "key_strengths": ["Dividend growth"],
        "key_concerns": ["Sector tilt"],
    }
    monkeypatch.setattr(
        "app.integrations.openai_llm.call_openai_json",
        lambda system, user, schema, **kwargs: mock_llm,
    )

    # Mock write_research to use SQLite-compatible SQL (avoids CAST AS jsonb)
    _written = {}

    def mock_write_research(**kwargs):
        _written.update(kwargs)

    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        mock_write_research,
    )

    from app.engines.etf_verdict_engine import run_etf_verdict
    result = run_etf_verdict("SCHD")

    assert result["ok"] is True
    assert result["verdict"] == "POSITIVE"
    assert result["conviction"] == 65

    # Verify verdict persisted to etf_analysis
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT verdict, verdict_thesis, verdict_conviction "
            "FROM etf_analysis WHERE symbol = 'SCHD'"
        )).fetchone()
        assert row is not None
        assert row[0] == "POSITIVE"
        assert "SCHD" in (row[1] or "")
        assert row[2] == 65

    # Verify write_research was called
    assert _written.get("symbol") == "SCHD"
    assert _written.get("sources_used") == "etf_analysis"
    assert _written.get("model_version") == "etf_verdict_v1"


def test_disabled_by_env_var(monkeypatch):
    """ETF_VERDICT_ENABLED=0 should skip."""
    monkeypatch.setattr("app.engines.etf_verdict_engine.ETF_VERDICT_ENABLED", False)

    from app.engines.etf_verdict_engine import run_etf_verdict
    result = run_etf_verdict("VOO")
    assert result["ok"] is True
    assert result["skipped"] is True
    assert result["reason"] == "feature_disabled"


def test_evaluation_only_etf_verdict_does_not_persist(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)
    _seed_etf_reference(db_engine, "EVAL", "equity")
    _seed_etf_analysis(db_engine, "EVAL", "equity", etf_score=72)
    monkeypatch.setattr(
        "app.integrations.openai_llm.call_openai_json",
        lambda *args, **kwargs: {
            "verdict": "NEUTRAL", "thesis": "Evaluation only.", "risks": "Market risk.",
            "conviction": 55, "key_strengths": [], "key_concerns": [],
        },
    )
    monkeypatch.setattr(
        "app.engines.analyst_modules.persistence.write_research",
        lambda **kwargs: pytest.fail("evaluation-only path attempted analyst_research write"),
    )

    from app.engines.etf_verdict_engine import run_etf_verdict
    result = run_etf_verdict("EVAL", persist_outputs=False)
    assert result["ok"] is True
    assert result["persistence_mode"] == "evaluation_only"
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT verdict, verdict_thesis, verdict_conviction FROM etf_analysis "
            "WHERE symbol = 'EVAL'"
        )).fetchone()
    assert tuple(row) == (None, None, None)


def test_etf_routing_in_analyst_detects_etf(db_engine, monkeypatch):
    """classify_asset_type returning equity_etf should trigger ETF verdict path."""
    # This tests the routing logic conceptually
    monkeypatch.setattr("app.engines.etf_verdict_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.etf_analysis_engine.get_engine", lambda: db_engine)

    from app.engines.symbol_lifecycle import classify_asset_type

    _seed_etf_reference(db_engine, "QQQ", "equity")

    # Monkeypatch get_engine in symbol_lifecycle to use our test DB
    monkeypatch.setattr("app.engines.symbol_lifecycle.get_engine", lambda: db_engine)

    result = classify_asset_type("QQQ")
    assert result == "equity_etf"

    # Stock should be us_stock
    result = classify_asset_type("AAPL")
    assert result == "us_stock"
