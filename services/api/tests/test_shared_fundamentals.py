from __future__ import annotations

import json
import pytest
from sqlalchemy import text

from tests.helpers import ts_ago, seed_analysis_packet


def test_missing_data_returns_fallback(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_fundamentals_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_fundamentals_analyst import run_shared_fundamentals_analyst

    result = run_shared_fundamentals_analyst(symbol="ZZZZ")
    assert isinstance(result, dict)
    assert result["symbol"] == "ZZZZ"
    assert result["quality_score"] is None
    assert result["signals"] == {}
    assert result["accounting_flags"] == []
    assert "No fundamentals" in result["summary"]
    assert result["claims"] == []


def test_with_seeded_packet(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_fundamentals_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_fundamentals_analyst import run_shared_fundamentals_analyst

    with db_engine.begin() as conn:
        seed_analysis_packet(conn, symbol="AAPL", user_id="default")

    result = run_shared_fundamentals_analyst(symbol="AAPL")
    assert result["symbol"] == "AAPL"
    assert result["quality_score"] is not None
    assert isinstance(result["signals"], dict)
    assert isinstance(result["claims"], list)
    assert result["asof_ts"] is not None


def test_accounting_flags_extracted(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_fundamentals_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_fundamentals_analyst import run_shared_fundamentals_analyst

    checklist = {
        "signals_merged": {"pe_ratio": 30},
        "facts_availability": {},
        "data_quality": {"score_0_100": 60},
        "red_flags": ["high_accruals_ratio", "receivable_growth_anomaly", "normal_metric"],
    }
    with db_engine.begin() as conn:
        seed_analysis_packet(conn, symbol="ENRN", user_id="default", checklist_json=checklist)

    result = run_shared_fundamentals_analyst(symbol="ENRN")
    assert len(result["accounting_flags"]) >= 1


def test_freshness_hours(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_fundamentals_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_fundamentals_analyst import run_shared_fundamentals_analyst

    with db_engine.begin() as conn:
        seed_analysis_packet(conn, symbol="MSFT", user_id="default", run_ts=ts_ago(hours=48))

    result = run_shared_fundamentals_analyst(symbol="MSFT")
    assert result["freshness_hours"] is not None
    assert result["freshness_hours"] > 40
