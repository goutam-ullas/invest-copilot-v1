"""Agentic flagship — the `run_research_plan` do-the-work tool.

Screens (mocked) → fans out PERSISTED Lead Analyst verdicts → ranks + sizes
deterministically → synthesizes an allocation + phased plan. We seed
analyst_research verdicts, mock the screener, and force the deterministic
synthesis path (call_openai_json raised) so the test needs no API key.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import copilot_tools as ct


def _seed_verdict(conn, symbol, view, conviction, target_base, upside_pct, price=100.0):
    ck = {
        "expected_price": target_base,
        "variant_perception": f"{symbol}: consensus underweights the durable driver.",
        "risk_reward_ratio": 2.0,
        "time_to_catalyst_days": 30,
        "per_scenario_blended_prices": {"bear": target_base * 0.8, "base": target_base, "bull": target_base * 1.3},
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
        "per_scenario_assumptions": {"base": {"growth": 0.12, "margin": 0.25, "wacc": 0.09,
                                              "terminal_growth": 0.025, "exit_multiple": 20}},
    }
    conn.execute(
        text("INSERT INTO analyst_research "
             "(symbol, model_version, run_ts, view, conviction, target_range, checklist_json, thesis_json) "
             "VALUES (:s, 'lead_analyst:v1', :ts, :v, :c, :tr, :ck, :th)"),
        {"s": symbol, "ts": "2026-06-05T00:00:00Z", "v": view, "c": conviction,
         "tr": json.dumps({"target_low": target_base * 0.8, "target_base": target_base,
                           "target_high": target_base * 1.3, "upside_pct": upside_pct}),
         "ck": json.dumps(ck), "th": json.dumps({"thesis_one_liner": f"{symbol} quality compounder."})},
    )
    conn.execute(
        text("INSERT INTO market_price_daily (symbol, region, ts, close, volume) VALUES (:s,'us',:ts,:c,1)"),
        {"s": symbol, "ts": "2026-06-05T00:00:00Z", "c": price},
    )


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, conviction REAL, "
            "target_range TEXT, checklist_json TEXT, thesis_json TEXT)"
        ))
        # 4 covered: 2 POSITIVE, 1 NEUTRAL, 1 NEGATIVE; AAAA/BBBB strongest.
        _seed_verdict(conn, "AAAA", "POSITIVE", 85, 150.0, 0.30)
        _seed_verdict(conn, "BBBB", "POSITIVE", 70, 130.0, 0.20)
        _seed_verdict(conn, "CCCC", "NEUTRAL", 55, 110.0, 0.05)
        _seed_verdict(conn, "DDDD", "NEGATIVE", 40, 80.0, -0.15)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    # Screener returns 6 names (EEEE/FFFF have NO verdict → skipped).
    monkeypatch.setattr(
        "app.engines.nl_screener.run_nl_screen",
        lambda query, max_results=15: {
            "ok": True, "filters_applied": [{"field": "sector", "operator": "=", "value": "Technology"}],
            "results": [{"symbol": s, "sector": "Technology", "score_total": 90 - i}
                        for i, s in enumerate(["AAAA", "BBBB", "CCCC", "DDDD", "EEEE", "FFFF"])],
            "total_matches": 6,
        },
    )
    # Force the deterministic synthesis path (no API key in tests).
    def _boom(*a, **k):
        raise RuntimeError("no llm in tests")
    monkeypatch.setattr("app.integrations.openai_llm.call_openai_json", _boom)
    return eng


def test_full_plan_deterministic(db_engine):
    out = ct.run_tool("run_research_plan",
                      {"screen_query": "quality growth tech", "amount_usd": 50000, "top_n": 5},
                      user_id=None)  # None → Pro gate skipped
    assert out["ok"] is True, out
    r = out["result"]
    assert r["type"] == "research_plan" and r["ok"] is True
    assert r["synthesis_source"] == "deterministic"
    syms = [a["symbol"] for a in r["allocation"]]
    # POSITIVE + NEUTRAL included; NEGATIVE (DDDD) excluded; uncovered skipped.
    assert "AAAA" in syms and "BBBB" in syms and "CCCC" in syms
    assert "DDDD" not in syms
    cand_syms = {c["symbol"]: c for c in r["candidates"]}
    assert cand_syms["DDDD"]["included"] is False
    assert cand_syms["EEEE"]["included"] is False and "no verdict" in cand_syms["EEEE"]["skip_reason"]
    # Highest conviction (AAAA) gets the largest sleeve.
    assert r["allocation"][0]["symbol"] == "AAAA"
    # Steps + disclaimer + phasing present.
    assert len(r["steps"]) >= 5
    assert "not personalized investment advice" in r["disclaimer"]
    assert r["phasing"] and r["phasing"][0]["day_offset"] == 0


def test_weights_capped_and_summed(db_engine):
    r = ct.run_tool("run_research_plan", {"screen_query": "tech", "amount_usd": 50000}, user_id=None)["result"]
    pcts = [a["pct_of_plan"] for a in r["allocation"]]
    # Sum ≈ 95% (5% cash buffer); no name dominates absurdly.
    assert abs(sum(pcts) - 95.0) < 1.5, pcts
    assert max(pcts) <= 60.0
    # Dollars track the percentages against the amount.
    total_dollars = sum(a.get("dollars", 0) for a in r["allocation"])
    assert abs(total_dollars - 50000 * 0.95) < 600, total_dollars


def test_pct_only_when_no_amount(db_engine):
    r = ct.run_tool("run_research_plan", {"screen_query": "tech"}, user_id=None)["result"]
    assert all("dollars" not in a for a in r["allocation"])
    assert all("pct_of_plan" in a for a in r["allocation"])


def test_empty_screen_graceful(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.nl_screener.run_nl_screen",
                        lambda query, max_results=15: {"ok": True, "results": [], "total_matches": 0})
    r = ct.run_tool("run_research_plan", {"screen_query": "nonsense xyz"}, user_id=None)["result"]
    assert r["ok"] is True
    assert r["allocation"] == []
    assert r["screen"]["candidates_found"] == 0


def test_disabled_flag(db_engine, monkeypatch):
    monkeypatch.setattr(ct, "RESEARCH_PLAN_ENABLED", False)
    r = ct.run_tool("run_research_plan", {"screen_query": "tech"}, user_id=None)["result"]
    assert r["ok"] is False and r["error"] == "feature_disabled"


def test_requires_query(db_engine):
    r = ct.run_tool("run_research_plan", {}, user_id=None)["result"]
    assert r["ok"] is False and "screen_query" in r["error"]
