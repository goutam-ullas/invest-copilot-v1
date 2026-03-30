from __future__ import annotations

import pytest
from sqlalchemy import text


def test_no_sector_data_returns_fallback(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_industry_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_industry_analyst import run_shared_industry_context

    result = run_shared_industry_context(symbol="ZZZZ")
    assert isinstance(result, dict)
    assert result["sector"] is None
    assert result["stance"] is None
    assert "No industry" in result["summary"] or "No sector" in result["summary"]
    assert result["claims"] == []


def test_returns_dict_structure(db_engine, monkeypatch):
    """Verify the returned dict has expected keys even with no data."""
    monkeypatch.setattr("app.engines.shared_industry_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_industry_analyst import run_shared_industry_context

    result = run_shared_industry_context(symbol="AAPL")
    assert isinstance(result, dict)
    assert "symbol" in result
    assert "sector" in result
    assert "summary" in result


def test_multiple_symbols_independent(db_engine, monkeypatch):
    """Each symbol call is independent."""
    monkeypatch.setattr("app.engines.shared_industry_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_industry_analyst import run_shared_industry_context

    r1 = run_shared_industry_context(symbol="AAPL")
    r2 = run_shared_industry_context(symbol="GOOG")
    assert r1["symbol"] == "AAPL"
    assert r2["symbol"] == "GOOG"
