from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# shared_analyst_agents.py tests
# ---------------------------------------------------------------------------


def test_core_analyst_tool(monkeypatch):
    monkeypatch.setattr(
        "app.engines.shared_analyst_agents.run_analyst_latest",
        lambda **kw: {"ok": True, "symbols_processed": 5},
    )
    from app.engines.shared_analyst_agents import run_shared_core_analyst_tool

    result = run_shared_core_analyst_tool(region="us", user_id="test")
    assert isinstance(result, dict)
    assert result.get("ok") is True or result.get("result", {}).get("ok") is True


def test_deep_dive_tool(monkeypatch):
    monkeypatch.setattr(
        "app.engines.shared_analyst_agents.run_analyst_deep_dive",
        lambda **kw: {"ok": True, "symbols": ["AAPL"]},
    )
    from app.engines.shared_analyst_agents import run_shared_deep_dive_tool

    result = run_shared_deep_dive_tool(region="us", user_id="test", symbols=["AAPL"])
    assert isinstance(result, dict)


def test_quality_eval_tool(monkeypatch):
    monkeypatch.setattr(
        "app.engines.shared_analyst_agents.run_quality_eval",
        lambda **kw: {"ok": True, "score": 85, "sample_size": 25},
    )
    from app.engines.shared_analyst_agents import run_shared_quality_eval_tool

    result = run_shared_quality_eval_tool(region="us", user_id="test")
    assert isinstance(result, dict)


def test_industry_analyst_tool(monkeypatch):
    monkeypatch.setattr(
        "app.engines.shared_analyst_agents.run_industry_analyst_latest",
        lambda **kw: {"ok": True, "industries_processed": 10},
    )
    from app.engines.shared_analyst_agents import run_shared_industry_analyst_tool

    result = run_shared_industry_analyst_tool(region="us", user_id="test")
    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# shared_data_agent.py tests
# ---------------------------------------------------------------------------


def test_discovery_tool(monkeypatch):
    monkeypatch.setattr(
        "app.engines.shared_data_agent.discovery_task",
        lambda **kw: {"ok": True, "symbols_discovered": 50},
    )
    from app.engines.shared_data_agent import run_discovery_tool

    result = run_discovery_tool(region="us")
    assert isinstance(result, dict)


def test_docloader_disabled(monkeypatch):
    monkeypatch.setattr("app.engines.shared_data_agent.get_doc_ingestion_enabled", lambda: False)
    from app.engines.shared_data_agent import run_docloader_tool

    result = run_docloader_tool(region="us")
    assert isinstance(result, dict)
    # When disabled, should return skipped in nested result or ok=False
    inner = result.get("result", result)
    assert inner.get("skipped") is True or result.get("ok") is False


def test_market_data_sync_tool(monkeypatch):
    monkeypatch.setattr(
        "app.engines.shared_data_agent.run_market_price_sync",
        lambda **kw: {"ok": True, "symbols_synced": 100},
    )
    from app.engines.shared_data_agent import run_market_data_sync_tool

    result = run_market_data_sync_tool(region="us")
    assert isinstance(result, dict)
