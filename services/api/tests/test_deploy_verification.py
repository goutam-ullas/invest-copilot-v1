from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import deploy_verification as dv


PLAN = {
    "ok": True,
    "allocation": [
        {"symbol": "NVDA", "pct_of_plan": 45, "sector": "Technology"},
        {"symbol": "MSFT", "pct_of_plan": 35, "sector": "Technology"},
        {"symbol": "KO", "pct_of_plan": 20, "sector": "Consumer Defensive"},
    ],
    "portfolio_fit": {"concentration_warnings": ["Adds to an already tech-heavy book"]},
    "overall_rationale": "Lean into AI compute.",
}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.deploy_verification.get_engine", lambda: eng)
    monkeypatch.setattr("app.engines.agent_progress.get_engine", lambda: eng)
    # Stub the regime reads used by deploy_plan_adversarial → get_regime_scenarios.
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime",
                        lambda conn=None: {"regime": "late_cycle"})
    monkeypatch.setattr("app.engines.macro_regime_outcomes.get_regime_outcomes",
                        lambda regime, dimension=None, region="us": [
                            {"bucket": "Information Technology", "horizon_months": 12, "fwd_return_mean": 0.05, "fwd_vol": 0.30, "sample_n": 30},
                        ])
    return eng


def test_adversarial_flags_concentration(db_engine):
    out = dv._h_deploy_plan_adversarial("u1", {}, PLAN)
    assert out["ok"]
    risks = " ".join(out["key_risks"])
    assert "NVDA" in risks  # 45% single-name flagged (>=25)
    assert "Technology" in risks  # 80% tech flagged (>=40)
    assert "tech-heavy" in risks  # portfolio_fit warning surfaced
    assert out["risk_inputs"]["biggest_position"]["symbol"] == "NVDA"


def test_finalize_validation(db_engine):
    bad = dv._h_finalize_deploy_review("u1", {"verdict": "YOLO"})
    assert bad["reconciliation_ok"] is False

    good = dv._h_finalize_deploy_review("u1", {
        "verdict": "adjust", "plan_risks": ["Too much in NVDA", "All tech"],
        "sizing_critique": "Trim NVDA to 30%.", "worst_case_drawdown": "-35% in a tech selloff"})
    assert good["reconciliation_ok"] is True
    assert good["verdict"]["verdict"] == "ADJUST"


def test_run_deploy_verification_persists(db_engine, monkeypatch):
    monkeypatch.setattr(dv, "DEPLOY_VERIFY_AGENT_ENABLED", True)
    # stub copilot run_tool (what-if / stress) so no real engines are hit
    monkeypatch.setattr("app.engines.copilot_tools.run_tool",
                        lambda name, params, user_id=None: {"ok": True, "result": {"stub": name}})

    def fake_loop(system, initial_message, tools, tool_executor, max_iterations, terminal_tool, model=None):
        tool_executor("apply_plan_what_if", {})
        tool_executor("stress_post_plan", {"scenario": "market_crash"})
        tool_executor("deploy_plan_adversarial", {})
        term = tool_executor(terminal_tool, {
            "verdict": "ADJUST",
            "plan_risks": ["80% tech concentration", "NVDA 45% single-name"],
            "sizing_critique": "Cap NVDA at 30%, add a non-tech sleeve.",
            "worst_case_drawdown": "-38% in a 2022-style tech derating",
            "regime_fit": "Late-cycle: tech beta is a double-edged sword."})
        return dict(term.get("verdict") or {})

    monkeypatch.setattr("app.integrations.openai_llm.call_claude_agentic", fake_loop)

    res = dv.run_deploy_verification("u1", PLAN, allocation_batch_id="batch-7")
    assert res["ok"], res
    assert res["verdict"]["verdict"] == "ADJUST"

    latest = dv.fetch_latest_deploy_review("u1", "batch-7")
    assert latest is not None
    assert latest["verdict"] == "ADJUST"
    assert "NVDA" in " ".join(latest["plan_risks"])
    assert latest["sizing_critique"].startswith("Cap NVDA")


def test_malformed_pct_does_not_raise(db_engine, monkeypatch):
    # Regression: a malformed allocation item (pct_of_plan=None) must not raise
    # out of the engine entry point while building the initial message.
    monkeypatch.setattr(dv, "DEPLOY_VERIFY_AGENT_ENABLED", True)
    monkeypatch.setattr("app.engines.copilot_tools.run_tool",
                        lambda name, params, user_id=None: {"ok": True, "result": {}})

    def fake_loop(system, initial_message, tools, tool_executor, max_iterations, terminal_tool, model=None):
        # building `initial_message` already happened without raising — that's the fix.
        term = tool_executor(terminal_tool, {"verdict": "PROCEED", "plan_risks": ["none material"]})
        return dict(term.get("verdict") or {})

    monkeypatch.setattr("app.integrations.openai_llm.call_claude_agentic", fake_loop)
    bad_plan = {"ok": True, "allocation": [{"symbol": "AAPL", "pct_of_plan": None}]}
    res = dv.run_deploy_verification("u1", bad_plan)  # must not raise
    assert res["ok"] is True


def test_run_skips_and_guards(db_engine, monkeypatch):
    monkeypatch.setattr(dv, "DEPLOY_VERIFY_AGENT_ENABLED", False)
    assert dv.run_deploy_verification("u1", PLAN)["skipped"] is True
    monkeypatch.setattr(dv, "DEPLOY_VERIFY_AGENT_ENABLED", True)
    assert dv.run_deploy_verification("u1", {"allocation": []})["error"] == "no_allocation"
    assert dv.run_deploy_verification("", PLAN)["error"] == "no_user"
