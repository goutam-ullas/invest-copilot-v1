from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import portfolio_review_agent as pra


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # seed a small portfolio
    with eng.connect() as conn:
        for sym, mv in [("AAPL", 40000.0), ("MSFT", 30000.0), ("NVDA", 20000.0), ("KO", 10000.0)]:
            conn.execute(
                text("INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, mkt_value) "
                     "VALUES (:u, :a, :s, :q, :m)"),
                {"u": "user-1", "a": "MAIN", "s": sym, "q": 10, "m": mv},
            )
        conn.commit()
    monkeypatch.setattr("app.engines.portfolio_review_agent.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.agent_progress.get_engine", lambda: eng)
    # Keep tests hermetic: no thesis data (→ unexamined weight), no price history
    # (→ betas default to 1.0). Stub thesis_health so it never touches a real DB.
    monkeypatch.setattr("app.engines.thesis_health.compute_thesis_health", lambda user_id, symbols: [])
    return eng


def test_load_holdings_weights(db_engine):
    holdings = pra._load_holdings("user-1")
    assert [h["symbol"] for h in holdings] == ["AAPL", "MSFT", "NVDA", "KO"]
    assert abs(holdings[0]["weight_pct"] - 40.0) < 0.1
    assert abs(sum(h["weight_pct"] for h in holdings) - 100.0) < 0.5


def test_stress_ranking(db_engine):
    out = pra._h_portfolio_stress_ranking("user-1", {})
    assert out["ok"]
    assert out["biggest_risk_contributor"]["symbol"] == "AAPL"  # highest weight, beta defaults equal
    assert "AAPL" in out["interpretation"]


def test_thesis_coherence_flags_unexamined(db_engine):
    out = pra._h_portfolio_thesis_coherence("user-1", {})
    assert out["ok"]
    # no thesis health seeded → 100% unexamined → conflict flagged (>=40%)
    assert out["no_thesis_weight_pct"] >= 40
    assert any(c["kind"] == "unexamined_weight" for c in out["conflicts"])


def test_scorecard_vote_counting():
    keep = pra._h_submit_portfolio_scorecard("u", {"scores": {
        "concentration": "POSITIVE", "coherence": "POSITIVE", "thesis_health": "POSITIVE",
        "factor_risk": "POSITIVE", "macro_fit": "POSITIVE", "liquidity": "POSITIVE"}})
    assert keep["suggested_verdict"] == "KEEP"

    reb = pra._h_submit_portfolio_scorecard("u", {"scores": {
        "concentration": "NEGATIVE", "coherence": "POSITIVE", "thesis_health": "POSITIVE",
        "factor_risk": "POSITIVE", "macro_fit": "POSITIVE", "liquidity": "POSITIVE"}})
    assert reb["suggested_verdict"] == "REBALANCE"

    piv = pra._h_submit_portfolio_scorecard("u", {"scores": {
        "concentration": "NEGATIVE", "coherence": "NEGATIVE", "thesis_health": "NEGATIVE",
        "factor_risk": "NEUTRAL", "macro_fit": "POSITIVE", "liquidity": "POSITIVE"}})
    assert piv["suggested_verdict"] == "PIVOT"


def test_finalize_validation():
    bad = pra._h_finalize_portfolio_review("u", {"verdict": "SELL_EVERYTHING"})
    assert bad["reconciliation_ok"] is False
    assert any("verdict must be" in e for e in bad["errors"])

    good = pra._h_finalize_portfolio_review("u", {
        "verdict": "rebalance", "the_one_thing": "Trim AAPL to 25%",
        "priorities": ["Trim AAPL", "Add a defensive sleeve"], "confidence": 65,
    })
    assert good["reconciliation_ok"] is True
    assert good["verdict"]["verdict"] == "REBALANCE"  # normalized upper
    assert good["verdict"]["the_one_thing"] == "Trim AAPL to 25%"


def test_run_portfolio_review_persists(db_engine, monkeypatch):
    monkeypatch.setattr(pra, "PORTFOLIO_REVIEW_AGENT_ENABLED", True)

    # Stub the agentic loop: drive the executor through the sequence, then
    # return the finalize verdict the way call_claude_agentic does.
    def fake_loop(system, initial_message, tools, tool_executor, max_iterations, terminal_tool, model=None):
        tool_executor("portfolio_stress_ranking", {})
        tool_executor("portfolio_thesis_coherence", {})
        tool_executor("portfolio_adversarial_challenge", {})
        tool_executor("submit_portfolio_scorecard", {"scores": {
            "concentration": "NEGATIVE", "coherence": "NEUTRAL", "thesis_health": "NEUTRAL",
            "factor_risk": "POSITIVE", "macro_fit": "POSITIVE", "liquidity": "POSITIVE"}})
        term = tool_executor(terminal_tool, {
            "verdict": "REBALANCE", "the_one_thing": "Trim AAPL — it's your biggest single risk.",
            "priorities": ["Trim AAPL to 25%", "Examine MSFT/NVDA theses"],
            "portfolio_bear_case": "A mega-cap tech drawdown hits 90% of the book.",
            "confidence": 62,
        })
        return dict(term.get("verdict") or {})

    monkeypatch.setattr("app.integrations.openai_llm.call_claude_agentic", fake_loop)

    res = pra.run_portfolio_review("user-1")
    assert res["ok"], res
    assert res["verdict"]["verdict"] == "REBALANCE"

    latest = pra.fetch_latest_portfolio_review("user-1")
    assert latest is not None
    assert latest["verdict"] == "REBALANCE"
    assert "Trim AAPL" in latest["the_one_thing"]
    assert latest["priorities"][0].startswith("Trim AAPL")
    assert latest["portfolio_bear_case"].startswith("A mega-cap")


def test_run_skips_when_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(pra, "PORTFOLIO_REVIEW_AGENT_ENABLED", False)
    res = pra.run_portfolio_review("user-1")
    assert res["skipped"] is True


def test_run_no_holdings(db_engine, monkeypatch):
    monkeypatch.setattr(pra, "PORTFOLIO_REVIEW_AGENT_ENABLED", True)
    res = pra.run_portfolio_review("ghost-user")
    assert res["ok"] is False
    assert res["error"] == "no_holdings"
