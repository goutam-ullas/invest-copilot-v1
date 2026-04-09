# tests/test_predictive_accuracy.py
"""Tests for predictive_accuracy and data_readiness engines."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── predictive_accuracy tests ──


def test_predictive_accuracy_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.predictive_accuracy.PREDICTIVE_ACCURACY_ENABLED", False)
    monkeypatch.setattr("app.evals.predictive_accuracy.get_engine", lambda: db_engine)
    from app.evals.predictive_accuracy import run_predictive_accuracy_snapshot
    result = run_predictive_accuracy_snapshot()
    assert result["ok"] is True
    assert result["skipped"] is True


def test_predictive_accuracy_runs_with_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.predictive_accuracy.PREDICTIVE_ACCURACY_ENABLED", True)
    monkeypatch.setattr("app.evals.predictive_accuracy.get_engine", lambda: db_engine)
    # Also monkeypatch all the sub-evals to avoid needing data
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.evals.valuation_backtest.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.evals.backtest_conviction.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.evals.eval_external_validation.get_engine", lambda: db_engine)

    from app.evals.predictive_accuracy import run_predictive_accuracy_snapshot
    result = run_predictive_accuracy_snapshot()
    assert result["ok"] is True
    assert "metrics" in result
    assert "skipped_evals" in result


def test_get_latest_no_snapshot(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.predictive_accuracy.get_engine", lambda: db_engine)
    from app.evals.predictive_accuracy import get_latest_predictive_accuracy
    result = get_latest_predictive_accuracy()
    assert result["ok"] is True
    assert result["skipped"] is True


# ── data_readiness tests ──


def test_data_readiness_empty_db(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.data_readiness.get_engine", lambda: db_engine)
    from app.evals.data_readiness import compute_data_readiness
    result = compute_data_readiness()
    assert result["ok"] is True
    assert "rankings_overview" in result
    assert "table_counts" in result
    assert "eval_readiness" in result
    assert "summary" in result


def _ensure_analyst_rankings(eng):
    """Create analyst_rankings if it doesn't exist (some migration sets may skip it)."""
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                analyst_view TEXT,
                conviction REAL,
                upside_pct REAL,
                target_range TEXT,
                price_snapshot TEXT,
                run_ts TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.commit()


@pytest.fixture
def db_engine_with_rankings(db_engine):
    """DB engine with analyst_rankings table created."""
    _ensure_analyst_rankings(db_engine)
    return db_engine


def test_data_readiness_with_rankings(db_engine_with_rankings, monkeypatch):
    monkeypatch.setattr("app.evals.data_readiness.get_engine", lambda: db_engine_with_rankings)
    # Seed some rankings
    with db_engine_with_rankings.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, upside_pct, run_ts)
            VALUES ('AAPL', 'us', 'POSITIVE', 75, 0.12, '2025-12-01T00:00:00Z')
        """))
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, upside_pct, run_ts)
            VALUES ('TSLA', 'us', 'NEGATIVE', 30, -0.15, '2025-12-01T00:00:00Z')
        """))
        conn.commit()

    from app.evals.data_readiness import compute_data_readiness
    result = compute_data_readiness()
    assert result["ok"] is True
    assert result["rankings_overview"]["total"] == 2
    assert result["rankings_overview"]["by_view"]["POSITIVE"] == 1
    assert result["rankings_overview"]["by_view"]["NEGATIVE"] == 1


def test_data_readiness_matured_counts(db_engine_with_rankings, monkeypatch):
    monkeypatch.setattr("app.evals.data_readiness.get_engine", lambda: db_engine_with_rankings)
    # Seed old ranking (matured 90d+)
    with db_engine_with_rankings.connect() as conn:
        conn.execute(text("""
            INSERT INTO analyst_rankings (symbol, region, analyst_view, conviction, upside_pct, run_ts)
            VALUES ('AAPL', 'us', 'POSITIVE', 75, 0.12, '2025-01-01T00:00:00Z')
        """))
        conn.commit()

    from app.evals.data_readiness import compute_data_readiness
    result = compute_data_readiness()
    assert result["ok"] is True
    # 2025-01-01 is well over 90 days ago
    assert result["matured_samples"]["90d"]["POSITIVE"] >= 1


# ── analyst.py view thresholds v2 tests ──


def test_analyst_view_v2_positive_lower_threshold():
    """V2 thresholds: upside >= 5% and composite >= 50 should be POSITIVE."""
    import os
    os.environ["ANALYST_VIEW_THRESHOLDS_V2"] = "1"
    # Re-import to pick up env var (module-level constant may be cached)
    from app.engines.analyst import _final_action_from_components, _safe_pct
    view, reason = _final_action_from_components(
        composite_score=52.0,
        upside_pct=0.06,
        target_available=True,
        data_quality_grade="medium",
    )
    assert view == "POSITIVE"


def test_analyst_view_v2_negative_wider():
    """V2 thresholds: composite < 48 should be NEGATIVE."""
    from app.engines.analyst import _final_action_from_components
    view, reason = _final_action_from_components(
        composite_score=46.0,
        upside_pct=0.03,
        target_available=True,
        data_quality_grade="medium",
    )
    assert view == "NEGATIVE"


def test_analyst_view_v2_slightly_negative_uses_composite():
    """V2: slightly negative upside with low composite → NEGATIVE instead of NEUTRAL."""
    from app.engines.analyst import _final_action_from_components
    view, reason = _final_action_from_components(
        composite_score=42.0,
        upside_pct=-0.02,
        target_available=True,
        data_quality_grade="medium",
    )
    assert view == "NEGATIVE"
    assert reason == "negative_upside_low_composite"


def test_analyst_view_v2_high_composite_no_target_positive():
    """V2: composite >= 68 without target range → POSITIVE."""
    from app.engines.analyst import _final_action_from_components
    view, reason = _final_action_from_components(
        composite_score=70.0,
        upside_pct=None,
        target_available=False,
        data_quality_grade="medium",
    )
    assert view == "POSITIVE"
    assert reason == "high_composite_no_target"
