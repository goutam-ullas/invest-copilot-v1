from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import top_down_orchestrator as tdo


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.top_down_orchestrator.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.agent_progress.get_engine", lambda: eng)
    # Stub the macro reads (Taxonomy-A bucket names from regime_outcomes).
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime",
                        lambda conn=None: {"regime": "late_cycle", "recession_prob": 0.44,
                                           "rate_trend": "falling", "active_signals": ["curve_inverted"]})
    monkeypatch.setattr("app.engines.macro_regime_outcomes.get_regime_outcomes",
                        lambda regime, dimension=None, region="us": [
                            {"bucket": "Information Technology", "horizon_months": 12, "fwd_return_mean": 0.14, "fwd_vol": 0.20, "sample_n": 40},
                            {"bucket": "Health Care", "horizon_months": 12, "fwd_return_mean": 0.09, "fwd_vol": 0.12, "sample_n": 35},
                            {"bucket": "Energy", "horizon_months": 12, "fwd_return_mean": -0.05, "fwd_vol": 0.28, "sample_n": 20},
                        ])
    monkeypatch.setattr("app.engines.macro_view.get_macro_view",
                        lambda region="us": {"favored_exposures": {"lean_into": ["Technology"], "avoid": ["Energy"]},
                                             "variant_view": "soft landing underpriced", "headline": "Late cycle, not recession"})
    monkeypatch.setattr("app.engines.sector_research.get_sector_detail",
                        lambda sector, user_id=None: {"sector": {"valuations": {"valuation_label": "fair", "median_pe": 24},
                                                                  "recommendation": "overweight", "composite_score": 0.7}})
    monkeypatch.setattr("app.engines.nl_screener.run_nl_screen",
                        lambda query, max_results=20: {"ok": True, "results": [
                            {"symbol": "NVDA", "sector": "Technology", "score_quality": 1.8, "score_momentum": 2.1, "pe_fwd": 30},
                            {"symbol": "MSFT", "sector": "Technology", "score_quality": 1.5, "score_momentum": 1.0, "pe_fwd": 28},
                        ], "total_matches": 2})
    return eng


def test_regime_sector_opportunities_normalizes_taxonomy(db_engine):
    out = tdo._h_get_regime_sector_opportunities({})
    assert out["regime"] == "late_cycle"
    assert out["recession_prob_pct"] == 0.44  # nowcast on 0-100 scale, passed through
    # Taxonomy A → B normalization
    fav_sectors = [f["sector"] for f in out["favored"]]
    assert "Technology" in fav_sectors and "Information Technology" not in fav_sectors
    assert out["favored"][0]["sector"] == "Technology"  # highest fwd_return_mean
    assert out["avoided"][0]["sector"] == "Energy"       # most negative
    assert out["house_view"]["lean_into"] == ["Technology"]


def test_sector_valuation_regime(db_engine):
    out = tdo._h_get_sector_valuation_regime({"sector": "Technology"})
    assert out["ok"]
    assert out["regime"] == "late_cycle"
    assert out["fwd_return_mean"] == 0.14
    assert out["valuation_label"] == "fair"
    assert out["recommendation"] == "overweight"


def test_screen_names_in_sector(db_engine):
    out = tdo._h_screen_names_in_sector({"sector": "Technology", "limit": 5})
    assert out["ok"]
    assert [n["symbol"] for n in out["names"]] == ["NVDA", "MSFT"]


def test_consumer_defensive_avoids_keyword_collision(db_engine, monkeypatch):
    # Regression: 'Consumer Defensive' must NOT screen as 'Consumer Cyclical'.
    # The NL parser matches 'consumer' before 'defensive', so we inject 'staples'.
    captured = {}
    monkeypatch.setattr("app.engines.nl_screener.run_nl_screen",
                        lambda query, max_results=20: (captured.update(q=query) or {"ok": True, "results": []}))
    tdo._h_screen_names_in_sector({"sector": "Consumer Defensive"})
    q = captured["q"].lower()
    assert "staples" in q
    assert "consumer" not in q  # the colliding keyword is gone
    # a non-colliding sector still uses its own name
    tdo._h_screen_names_in_sector({"sector": "Technology"})
    assert "technology" in captured["q"].lower()


def test_regime_scenarios_downside_band(db_engine):
    out = tdo._h_get_regime_scenarios({"sector": "Technology"})
    assert out["ok"]
    assert out["expected_return_12m"] == 0.14
    assert out["downside_1sigma"] == pytest.approx(0.14 - 0.20)
    assert "late_cycle" in out["interpretation"]


def test_scorecard_and_finalize_validation(db_engine):
    sc = tdo._h_submit_topdown_scorecard({"scores": {
        "regime_clarity": "POSITIVE", "valuation": "POSITIVE", "breadth": "POSITIVE", "rotation": "NEUTRAL"}})
    assert sc["suggested_stance"] == "constructive"

    bad = tdo._h_finalize_market_read({"favored_sectors": []})
    assert bad["reconciliation_ok"] is False

    good = tdo._h_finalize_market_read({
        "regime": "late_cycle", "thesis": "Lean into quality tech.",
        "favored_sectors": ["Technology", "Healthcare"], "avoided_sectors": ["Energy"],
        "name_shortlist": ["NVDA", "MSFT"], "variant_vs_consensus": "soft landing underpriced"})
    assert good["reconciliation_ok"] is True
    assert good["verdict"]["favored_sectors"] == ["Technology", "Healthcare"]


def test_run_market_read_persists(db_engine, monkeypatch):
    monkeypatch.setattr(tdo, "TOP_DOWN_AGENT_ENABLED", True)

    def fake_loop(system, initial_message, tools, tool_executor, max_iterations, terminal_tool, model=None):
        tool_executor("get_regime_sector_opportunities", {})
        tool_executor("get_sector_valuation_regime", {"sector": "Technology"})
        tool_executor("screen_names_in_sector", {"sector": "Technology"})
        tool_executor("submit_topdown_scorecard", {"scores": {"regime_clarity": "POSITIVE", "valuation": "NEUTRAL", "breadth": "POSITIVE", "rotation": "POSITIVE"}})
        term = tool_executor(terminal_tool, {
            "regime": "late_cycle", "thesis": "Quality tech over energy.",
            "favored_sectors": ["Technology"], "avoided_sectors": ["Energy"],
            "name_shortlist": ["NVDA", "MSFT"], "variant_vs_consensus": "soft landing underpriced",
            "market_bear_case": "A rate re-acceleration breaks the soft-landing thesis."})
        return dict(term.get("verdict") or {})

    monkeypatch.setattr("app.integrations.openai_llm.call_claude_agentic", fake_loop)

    res = tdo.run_market_read("us")
    assert res["ok"], res
    latest = tdo.fetch_latest_market_read("us")
    assert latest["regime"] == "late_cycle"
    assert latest["favored_sectors"] == ["Technology"]
    assert latest["name_shortlist"] == ["NVDA", "MSFT"]
    assert latest["market_bear_case"].startswith("A rate")


def test_finalize_regime_label_overrides_prose(db_engine):
    # The LLM sometimes dumps prose into `regime`; finalize must coerce it to the
    # canonical SHORT label from the live regime read (db_engine stubs it to late_cycle).
    out = tdo._h_finalize_market_read({
        "regime": "US Expansion — Falling Rates. Nowcast recession 0.44% but curve model 26%...",
        "thesis": "Lean into quality.", "favored_sectors": ["Technology"]})
    assert out["reconciliation_ok"] is True
    assert out["verdict"]["regime"] == "late_cycle"  # short canonical label, not prose


def test_finalize_regime_not_overridden_for_non_us(db_engine):
    # db_engine stubs get_latest_regime → late_cycle (US). A non-US read must NOT
    # be clobbered with the US regime; it keeps the model's (truncated) label.
    out = tdo._h_finalize_market_read({
        "region": "eu", "regime": "EU Late Cycle", "thesis": "t", "favored_sectors": ["Energy"]})
    assert out["verdict"]["regime"] == "EU Late Cycle"  # NOT "late_cycle"


def test_finalize_regime_truncates_when_no_live_regime(monkeypatch):
    # No live regime → long prose is truncated to a short label (not left as a paragraph).
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime", lambda conn=None: None)
    out = tdo._h_finalize_market_read({
        "regime": "US Expansion — Falling Rates. " + ("x" * 200),
        "thesis": "t", "favored_sectors": ["Energy"]})
    assert len(out["verdict"]["regime"]) <= 48
    assert "US Expansion" in out["verdict"]["regime"]


def test_run_skips_when_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(tdo, "TOP_DOWN_AGENT_ENABLED", False)
    assert tdo.run_market_read("us")["skipped"] is True
