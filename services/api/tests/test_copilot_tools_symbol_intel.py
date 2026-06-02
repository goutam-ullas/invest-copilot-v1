"""Tests for the research-agent tools: symbol_intel, recall_prior_work,
refresh_la_verdict, and the chat-path numeric self-check (2026-06-02)."""
from __future__ import annotations

import app.engines.copilot_tools as ct
import app.routes.advisor as adv


# ---------------------------------------------------------------------------
# symbol_intel
# ---------------------------------------------------------------------------

def _stub_map(monkeypatch, overrides):
    """Replace _INTEL_MAP with stub (fetch, compact) pairs. `overrides` maps
    signal -> the dict|list|None the fetch should return; compact is identity-ish."""
    new_map = {}
    for sig, raw in overrides.items():
        def _mk(r):
            return (lambda _sym, _r=r: _r), (lambda d: {"available": True, **(d if isinstance(d, dict) else {"items": d})})
        new_map[sig] = _mk(raw)
    monkeypatch.setattr(ct, "_INTEL_MAP", new_map)
    monkeypatch.setattr(ct, "_INTEL_VALID", set(new_map))
    monkeypatch.setattr(ct, "_INTEL_CORE", tuple(new_map))


def test_symbol_intel_returns_requested_blocks(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    _stub_map(monkeypatch, {"consensus": {"x": 1}, "insider": {"y": 2}})
    out = ct._symbol_intel({"symbol": "nvda", "signals": ["consensus", "insider"]})
    assert out["type"] == "symbol_intel" and out["symbol"] == "NVDA"
    assert set(out["signals"]) == {"consensus", "insider"}
    assert out["signals"]["consensus"]["available"] is True
    assert "citation_guidance" in out


def test_symbol_intel_default_core_set(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    _stub_map(monkeypatch, {"consensus": {"x": 1}, "insider": {"y": 2}, "transcript": {"z": 3}, "news": {"w": 4}})
    out = ct._symbol_intel({"symbol": "AAPL"})  # no signals → core set
    assert set(out["signals"]) == {"consensus", "insider", "transcript", "news"}


def test_symbol_intel_rejects_etf(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: True)
    out = ct._symbol_intel({"symbol": "SPY"})
    assert out.get("is_etf") is True
    assert "signals" not in out


def test_symbol_intel_unknown_signal_filtered(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    _stub_map(monkeypatch, {"consensus": {"x": 1}})
    out = ct._symbol_intel({"symbol": "NVDA", "signals": ["bogus", "consensus", "also_fake"]})
    assert set(out["signals"]) == {"consensus"}


def test_symbol_intel_missing_data_is_available_false(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)
    # consensus returns None (no data); insider returns a dict
    _stub_map(monkeypatch, {"consensus": None, "insider": {"y": 2}})
    out = ct._symbol_intel({"symbol": "NVDA", "signals": ["consensus", "insider"]})
    assert out["signals"]["consensus"] == {"available": False}
    assert out["signals"]["insider"]["available"] is True


def test_symbol_intel_fetcher_raising_does_not_crash(monkeypatch):
    monkeypatch.setattr("app.engines.etf_constituents_engine.is_etf", lambda s: False)

    def _boom(_sym):
        raise RuntimeError("db down")

    monkeypatch.setattr(ct, "_INTEL_MAP", {
        "consensus": (_boom, lambda d: {"available": True}),
        "insider": ((lambda _s: {"ok": 1}), lambda d: {"available": True}),
    })
    monkeypatch.setattr(ct, "_INTEL_VALID", {"consensus", "insider"})
    out = ct._symbol_intel({"symbol": "NVDA", "signals": ["consensus", "insider"]})
    assert out["signals"]["consensus"] == {"available": False}      # raised → degraded
    assert out["signals"]["insider"]["available"] is True            # other block intact


def test_symbol_intel_requires_symbol():
    assert "error" in ct._symbol_intel({})


# ---------------------------------------------------------------------------
# recall_prior_work
# ---------------------------------------------------------------------------

def test_recall_prior_work_absent(monkeypatch):
    monkeypatch.setattr("app.engines.knowledge_base.get_knowledge_summary",
                        lambda s: {"total_active": 0, "by_type": {}, "last_updated": None})
    out = ct._recall_prior_work({"symbol": "NVDA"})
    assert out["available"] is False
    assert "guidance" in out


def test_recall_prior_work_present(monkeypatch):
    monkeypatch.setattr("app.engines.knowledge_base.get_knowledge_summary",
                        lambda s: {"total_active": 3, "by_type": {"key_risk": 2}, "last_updated": "2026-05-22"})
    out = ct._recall_prior_work({"symbol": "NVDA"})
    assert out["available"] is True
    assert out["knowledge"]["count"] == 3


# ---------------------------------------------------------------------------
# refresh_la_verdict — tri-state
# ---------------------------------------------------------------------------

def test_refresh_la_verdict_pending(monkeypatch):
    monkeypatch.setattr("app.engines.analysis_eligibility.ensure_analysis_for_click",
                        lambda uid, sym, region="us": {"status": "pending", "run_id": "r1"})
    out = ct._refresh_la_verdict({"symbol": "NVDA"}, user_id="u1")
    assert out["status"] == "pending"
    assert "few minutes" in out["message"]


def test_refresh_la_verdict_ready(monkeypatch):
    monkeypatch.setattr("app.engines.analysis_eligibility.ensure_analysis_for_click",
                        lambda uid, sym, region="us": {"status": "ready", "cached": True})
    out = ct._refresh_la_verdict({"symbol": "NVDA"}, user_id="u1")
    assert out["status"] == "ready" and "get_la_verdict" in out["message"]


def test_refresh_la_verdict_quota_blocked(monkeypatch):
    monkeypatch.setattr("app.engines.analysis_eligibility.ensure_analysis_for_click",
                        lambda uid, sym, region="us": {"status": "blocked", "reason": "starter_quota"})
    out = ct._refresh_la_verdict({"symbol": "NVDA"}, user_id="u1")
    assert out["status"] == "blocked" and "limit" in out["message"].lower()


# ---------------------------------------------------------------------------
# numeric self-check (advisor.py pure fn)
# ---------------------------------------------------------------------------

def test_numeric_selfcheck_flags_ungrounded():
    res = adv._numeric_selfcheck(
        "Our target is $150 and the weight is 21%, but upside is +30%.",
        [("valuation_deep_dive", {"target_base": 150.0, "weight_pct": 21.0})],
    )
    assert res["checked"] == 3
    assert "30%" in res["ungrounded"]      # 30 not in tool data
    assert "$150" not in res["ungrounded"]  # grounded
    assert "21%" not in res["ungrounded"]   # grounded


def test_numeric_selfcheck_all_grounded():
    res = adv._numeric_selfcheck(
        "NVDA at $150 with 21% weight.",
        [("x", {"a": 150.0, "b": 21.0})],
    )
    assert res["ungrounded"] == []


# ---------------------------------------------------------------------------
# compact + summarize branches (advisor.py)
# ---------------------------------------------------------------------------

def test_compact_drops_unavailable_blocks():
    out = adv._compact_for_llm("symbol_intel", {
        "type": "symbol_intel", "symbol": "NVDA",
        "signals": {"consensus": {"available": True, "x": 1}, "short": {"available": False}},
    })
    assert set(out["signals"]) == {"consensus"}
    assert out["no_data_for"] == ["short"]


def test_summarize_symbol_intel_oneliner():
    s = adv._summarize_tool_result("symbol_intel", {
        "symbol": "NVDA",
        "signals": {"consensus": {"available": True}, "insider": {"available": True}, "short": {"available": False}},
    })
    assert "NVDA intel:" in s and "consensus" in s and "insider" in s
    s2 = adv._summarize_tool_result("symbol_intel", {"symbol": "ABC", "signals": {"news": {"available": False}}})
    assert "no supplementary data" in s2


# ---------------------------------------------------------------------------
# get_la_verdict depth="full" — surface the analyst's reasoning
# ---------------------------------------------------------------------------

def test_la_reasoning_block_trims_and_drops_empties():
    cl = {
        "base_cases": [{"title": "Moat", "body": "Network effects compound."}],
        "bull_cases": [],                                  # empty → dropped
        "bear_cases": [{"description": "Regulatory overhang."}],
        "quality_narrative": "Durable high-ROIC franchise.",
        "methodology_used": ["dcf", "peer", "reverse_dcf"],
        "catalysts": ["Q2 earnings", "product launch"],
        "caveats": [{"severity": "high", "category": "reg", "description": "Antitrust suit pending."}],
        "per_scenario_assumptions": {"base": {"revenue_cagr": 0.12, "wacc": 0.09, "junk": "x"}},
        "primary_risk": "competition",
    }
    r = ct._la_reasoning_block(cl)
    assert "bull_cases" not in r                            # empty dropped by the truthy filter
    assert r["base_cases"][0]["title"] == "Moat"
    assert r["bear_cases"][0]["body"] == "Regulatory overhang."
    assert r["caveats"][0]["severity"] == "high"
    assert r["per_scenario_assumptions"]["base"] == {"revenue_cagr": 0.12, "wacc": 0.09}  # junk trimmed
    assert r["quality_narrative"] and r["methodology_used"] == ["dcf", "peer", "reverse_dcf"]


def test_get_la_verdict_has_depth_param():
    gv = [t for t in ct.TOOLS if t["name"] == "get_la_verdict"][0]
    assert "depth" in gv["parameters"]["properties"]
    assert gv["parameters"]["properties"]["depth"]["enum"] == ["summary", "full"]
