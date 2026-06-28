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
