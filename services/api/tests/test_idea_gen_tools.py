from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.engines import copilot_tools as ct


def test_explain_idea_rank_decomposes(monkeypatch):
    monkeypatch.setattr(ct, "_get_la_verdict",
                        lambda params, user_id=None: {"ok": True, "symbol": "NVDA",
                                                      "conviction_score": 75, "upside_pct": 0.30,
                                                      "verdict_age_days": 3})
    out = ct._explain_idea_rank({"symbol": "NVDA"})
    assert out["ok"]
    assert out["dominant_factor"] == "conviction"
    conv = next(f for f in out["factors"] if f["factor"] == "conviction")
    assert conv["points"] == pytest.approx(37.5, abs=0.1)  # 0.5 * 0.75 * 100
    er = next(f for f in out["factors"] if f["factor"] == "expected_return")
    assert er["points"] == pytest.approx(12.0, abs=0.1)    # 0.2 * clamp(0.6) * 100
    assert 55 <= out["score_excl_fit"] <= 70


def test_explain_idea_rank_no_verdict(monkeypatch):
    monkeypatch.setattr(ct, "_get_la_verdict", lambda params, user_id=None: {"ok": False, "reason": "no_recent_verdict"})
    out = ct._explain_idea_rank({"symbol": "ZZZ"})
    assert out["ok"] is False


def test_refine_screen_no_loosen_when_results(monkeypatch):
    monkeypatch.setattr("app.engines.nl_screener.run_nl_screen",
                        lambda query, max_results=20: {"ok": True, "results": [{"symbol": "AAPL"}], "total_matches": 1})
    out = ct._refine_screen({"query": "quality tech"})
    assert out["ok"] and out["relaxed"] is False
    assert out["results"][0]["symbol"] == "AAPL"


def test_refine_screen_loosens_on_zero(monkeypatch):
    calls = {"n": 0}

    def fake_screen(query, max_results=20):
        calls["n"] += 1
        # first (constrained) call → empty; second (loosened) → hits
        if calls["n"] == 1:
            return {"ok": True, "results": [], "total_matches": 0}
        return {"ok": True, "results": [{"symbol": "MSFT"}], "total_matches": 1}

    monkeypatch.setattr("app.engines.nl_screener.run_nl_screen", fake_screen)
    out = ct._refine_screen({"query": "tech p/e under 10 large cap"})
    assert out["ok"] and out["relaxed"] is True
    assert "P/E filter" in out["removed_constraints"]
    assert out["results"][0]["symbol"] == "MSFT"
    assert "p/e" not in out["query_used"].lower()


def test_challenge_idea_returns_bear(monkeypatch):
    cl = {"adversarial_challenge": {
        "strongest_bear_case": "TAM saturates by FY27",
        "thesis_challenge": "Growth decelerates faster than consensus.",
        "rebuttals": [{"assumption_targeted": "20% growth", "rebuttal": "comps harden", "severity": "high"}],
        "items": [{"title": "10-K risk", "source_url": "http://edgar"}],
    }}
    monkeypatch.setattr(ct, "_fetch_la_adversarial", lambda sym: (cl, "POSITIVE", 72))
    out = ct._challenge_idea({"symbol": "NVDA"})
    assert out["ok"]
    assert out["strongest_bear_case"].startswith("TAM")
    assert out["view"] == "POSITIVE" and out["conviction"] == 72
    assert out["rebuttals"][0]["severity"] == "high"


def test_challenge_idea_no_verdict(monkeypatch):
    monkeypatch.setattr(ct, "_fetch_la_adversarial", lambda sym: None)
    out = ct._challenge_idea({"symbol": "ZZZ"})
    assert out["ok"] is False and out["reason"] == "no_verdict"


def test_backtest_screen_aggregates(monkeypatch):
    monkeypatch.setattr("app.engines.nl_screener.run_nl_screen",
                        lambda query, max_results=20: {"ok": True, "results": [{"symbol": "NVDA"}, {"symbol": "KO"}]})
    # NVDA: +~ steady up; KO: slightly down
    monkeypatch.setattr("app.engines.risk_analytics._fetch_returns",
                        lambda conn, symbols, lookback_days=252: {"NVDA": [0.01] * 50, "KO": [-0.001] * 50})
    monkeypatch.setattr("app.db.get_engine", lambda: create_engine("sqlite://"))
    out = ct._backtest_screen({"query": "quality tech", "lookback_days": 252})
    assert out["ok"]
    assert out["n_names"] == 2
    assert out["best"]["symbol"] == "NVDA"
    assert out["hit_rate_pct"] == 50.0  # 1 of 2 positive
    assert "survivorship" in out["caveat"]


def test_registration_gated(monkeypatch):
    import importlib
    monkeypatch.setenv("IDEA_GEN_TOOLS_ENABLED", "1")
    importlib.reload(ct)
    names = {t["name"] for t in ct.TOOLS}
    assert {"explain_idea_rank", "refine_screen", "challenge_idea", "backtest_screen"} <= names
    # auto-exposed to the chat loop
    assert "challenge_idea" in {d["name"] for d in ct.get_anthropic_tool_definitions()}
    monkeypatch.delenv("IDEA_GEN_TOOLS_ENABLED", raising=False)
    importlib.reload(ct)
