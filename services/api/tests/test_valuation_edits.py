"""Persistence sprint: valuation-edit store + research-plan-on-workspace.

Running the migrations on a fresh SQLite DB also validates the two new
migrations (v20260608_0170 valuation_edits + v20260608_0171 research_plan_json).
"""
import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import valuation_edits, workspace_engine


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(valuation_edits, "get_engine", lambda: eng)
    monkeypatch.setattr(workspace_engine, "get_engine", lambda: eng)
    return eng


def test_valuation_edits_roundtrip(db):
    assert valuation_edits.get_valuation_edits("u1", "NVDA") is None
    r = valuation_edits.save_valuation_edits(
        "u1", "nvda",
        assumptions={"base": {"revenue_growth_cagr": 0.18}},
        method_weights={"dcf": 0.6, "forward_pe": 0.4},
        probabilities={"bull": 0.3, "base": 0.5, "bear": 0.2},
    )
    assert r["ok"] and r["symbol"] == "NVDA"          # symbol normalized
    got = valuation_edits.get_valuation_edits("u1", "NVDA")
    assert got and got["method_weights"]["dcf"] == 0.6
    assert got["probabilities"]["bear"] == 0.2
    assert got["assumptions"]["base"]["revenue_growth_cagr"] == 0.18


def test_valuation_edits_upsert_scope_and_clear(db):
    valuation_edits.save_valuation_edits("u1", "AAPL", method_weights={"dcf": 1.0})
    valuation_edits.save_valuation_edits("u1", "AAPL", method_weights={"dcf": 0.5, "peer": 0.5})
    got = valuation_edits.get_valuation_edits("u1", "AAPL")
    assert got["method_weights"] == {"dcf": 0.5, "peer": 0.5}   # upsert, not duplicate
    assert valuation_edits.get_valuation_edits("u2", "AAPL") is None  # per-user scoped
    valuation_edits.save_valuation_edits("u1", "AAPL")          # empty save → clear
    assert valuation_edits.get_valuation_edits("u1", "AAPL") is None


def test_workspace_research_plan_persist(db):
    wid = workspace_engine.create_workspace("u1", "My research")["workspace_id"]
    plan = {"objective": "quality growth", "allocation": [{"symbol": "MSFT", "pct_of_plan": 22.0}]}
    assert workspace_engine.update_workspace(wid, user_id="u1", research_plan=plan)["ok"]
    ws = workspace_engine.get_workspace(wid, user_id="u1")
    assert ws["research_plan"]["objective"] == "quality growth"
    assert ws["research_plan"]["allocation"][0]["symbol"] == "MSFT"
    # a workspace with no plan reads None
    wid2 = workspace_engine.create_workspace("u1", "Empty")["workspace_id"]
    assert workspace_engine.get_workspace(wid2, user_id="u1")["research_plan"] is None
