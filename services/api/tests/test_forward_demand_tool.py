"""Tests for the get_forward_demand Lead Analyst tool — Phase 4a of the
real-economy depth program. Gate behaviour + handler grounding/safety. The
handler resolves industry via company_profiles (created by migrations) and
reads the Phase-1 real-economy substrate. Must never raise."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.analyst_tools as at


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    run_migrations(engine=engine)
    return engine


def test_tool_gated_off_by_default(monkeypatch):
    monkeypatch.delenv("LA_FORWARD_DEMAND_TOOL_ENABLED", raising=False)
    names = {t["name"] for t in at.get_analyst_tool_definitions()}
    assert "get_forward_demand" not in names


def test_tool_shown_when_flag_on(monkeypatch):
    monkeypatch.setenv("LA_FORWARD_DEMAND_TOOL_ENABLED", "1")
    names = {t["name"] for t in at.get_analyst_tool_definitions()}
    assert "get_forward_demand" in names


def test_handler_returns_substrate_for_known_symbol(eng):
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO company_profiles (symbol, sector, industry) "
            "VALUES ('F', 'Consumer Discretionary', 'Auto - Manufacturers')"
        ))
        for d, v in (("2026-01-01", 16.2), ("2026-06-01", 15.4)):
            conn.execute(text(
                "INSERT INTO macro_panel (asof_date, indicator, value, source, category, region) "
                "VALUES (:d, 'auto_saar', :v, 'T', 'real_demand', 'US')"), {"d": d, "v": v})
        conn.commit()
        res = at.run_analyst_tool("get_forward_demand", {}, symbol="F", conn=conn)
    assert res["ok"] is True
    assert res["industry"] == "Auto - Manufacturers"
    inds = [d["indicator"] for d in res.get("forward_demand_drivers", [])]
    assert "auto_saar" in inds


def test_handler_safe_on_unknown_symbol(eng):
    with eng.connect() as conn:
        res = at.run_analyst_tool("get_forward_demand", {}, symbol="ZZZZ", conn=conn)
    assert res["ok"] is True
    assert res.get("industry") in (None, "")
    assert "forward_demand_drivers" in res


def test_handler_returns_demand_composition(eng):
    # Phase 6: the handler surfaces the industry's demand_composition when present.
    import json
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO company_profiles (symbol, sector, industry) "
            "VALUES ('NVDA', 'Technology', 'Semiconductors')"
        ))
        comp = {"headline_growth": 0.144, "components": [
            {"name": "AI/HBM", "share_pct": 65, "growth": 0.30, "trend": "supply-short"},
            {"name": "non-AI", "share_pct": 35, "growth": -0.05, "trend": "digesting"},
        ], "swing_factor": "mix-shift to AI"}
        conn.execute(text(
            "INSERT INTO industry_outlook (as_of_date, industry, cycle_position, "
            "regulatory_pressure, catalysts_json, risks_json, confidence_score, "
            "sources_json, demand_supply_balance, demand_composition_json) "
            "VALUES ('2026-06-28','Semiconductors','mid_expansion','low','[]','[]',0.7,'{}',0.45,:dc)"
        ), {"dc": json.dumps(comp)})
        conn.commit()
        res = at.run_analyst_tool("get_forward_demand", {}, symbol="NVDA", conn=conn)
    assert res["ok"] is True
    ids = res.get("industry_demand_supply") or {}
    dc = ids.get("demand_composition")
    assert dc is not None
    assert dc["components"][0]["name"] == "AI/HBM"
    assert dc["components"][0]["growth"] == 0.30
