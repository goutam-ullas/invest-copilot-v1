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


# ---------------------------------------------------------------------------
# Stage 2 — market_pulse / sector_lens / rank_symbols
# ---------------------------------------------------------------------------
import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def screen_db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'s.db'}")
    with eng.connect() as c:
        c.execute(text("""CREATE TABLE screen_results (
            symbol TEXT, sector TEXT, pe_fwd REAL, ps_fwd REAL, ev_ebitda REAL,
            rev_cagr_3y REAL, mom_12m REAL, score_value REAL, score_growth REAL,
            score_quality REAL, score_momentum REAL, score_risk REAL, score_total REAL, run_ts TEXT)"""))
        rows = [
            ("NVDA","Information Technology",40,20,30,0.45,0.6,55,90,80,85,60,82,"2026-06-01"),
            ("AMD","Information Technology",30,8,22,0.25,0.3,60,70,65,55,50,64,"2026-06-01"),
            ("INTC","Information Technology",15,2,9,0.02,-0.2,80,30,40,20,55,42,"2026-06-01"),
            ("JPM","Financials",12,3,None,0.06,0.1,75,40,60,50,65,58,"2026-06-01"),
        ]
        for r in rows:
            c.execute(text("""INSERT INTO screen_results VALUES
                (:a,:b,:c,:d,:e,:f,:g,:h,:i,:j,:k,:l,:m,:n)"""),
                dict(zip("abcdefghijklmn", r)))
        c.commit()
    return eng


def test_market_pulse(monkeypatch):
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime",
        lambda conn=None: {"asof_date": "2026-06-01", "regime": "late_cycle",
                           "recession_prob": 0.28, "expansion_score": 55.0,
                           "rate_trend": "falling", "active_signals": ["curve_inverted"]})
    out = ct._market_pulse({})
    assert out["available"] is True and out["regime"] == "late_cycle"
    assert out["active_signals"] == ["curve_inverted"]


def test_sector_lens_medians(screen_db, monkeypatch):
    monkeypatch.setattr("app.engines.copilot_tools.get_engine", lambda: screen_db, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: screen_db)
    out = ct._sector_lens({"sector": "information technology"})  # case-insensitive
    assert out["available"] is True and out["count"] == 3
    assert out["medians"]["pe_fwd"] == 30          # median of 40/30/15
    assert out["top_by_score"][0]["symbol"] == "NVDA"  # highest score_total


def test_sector_lens_unknown(screen_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: screen_db)
    out = ct._sector_lens({"sector": "Utilities"})
    assert out["available"] is False


def test_rank_symbols_by_quality(screen_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: screen_db)
    out = ct._rank_symbols({"symbols": ["nvda", "amd", "intc"], "by": "quality"})
    assert out["available"] is True and out["ranked_by"] == "quality"
    assert [r["symbol"] for r in out["ranked"]] == ["NVDA", "AMD", "INTC"]  # 80/65/40
    assert out["ranked"][0]["rank"] == 1


def test_rank_symbols_missing_flagged(screen_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: screen_db)
    out = ct._rank_symbols({"symbols": ["NVDA", "ZZZZ"], "by": "overall"})
    assert out["missing"] == ["ZZZZ"]


def test_rank_symbols_needs_two():
    assert "error" in ct._rank_symbols({"symbols": ["NVDA"]})


def test_sector_lens_alias_resolution(screen_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: screen_db)
    # "tech" / "semiconductors" resolve to the stored 'Information Technology' label
    for name in ("tech", "semiconductors"):
        out = ct._sector_lens({"sector": name})
        assert out["available"] is True, name
        assert out["count"] == 3


def test_sector_lens_unknown_lists_available(screen_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: screen_db)
    out = ct._sector_lens({"sector": "Crypto"})
    assert out["available"] is False
    assert "Information Technology" in out["available_sectors"]


# ---------------------------------------------------------------------------
# market breadth + sector rotation (engine + market_pulse extension)
# ---------------------------------------------------------------------------
from app.engines import market_breadth as mb


@pytest.fixture
def breadth_db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'b.db'}")
    with eng.connect() as c:
        c.execute(text("""CREATE TABLE screen_results (
            symbol TEXT, sector TEXT, price REAL, mom_12m REAL,
            score_momentum REAL, run_ts TEXT)"""))
        # prior run (yesterday)
        prior = [("AAA","Technology",100,0.3,70),("BBB","Technology",100,0.2,60),
                 ("CCC","Energy",100,-0.1,30),("DDD","Energy",100,0.0,40)]
        for s,sec,p,m,sm in prior:
            c.execute(text("INSERT INTO screen_results VALUES (:s,:sec,:p,:m,:sm,'2026-06-01')"),
                      dict(s=s,sec=sec,p=p,m=m,sm=sm))
        # latest run (today): AAA/BBB up (Tech advancing), CCC down/DDD flat (Energy weak)
        latest = [("AAA","Technology",110,0.35,72),("BBB","Technology",105,0.25,62),
                  ("CCC","Energy",95,-0.15,28),("DDD","Energy",100,0.0,38)]
        for s,sec,p,m,sm in latest:
            c.execute(text("INSERT INTO screen_results VALUES (:s,:sec,:p,:m,:sm,'2026-06-02')"),
                      dict(s=s,sec=sec,p=p,m=m,sm=sm))
        c.commit()
    return eng


def test_compute_breadth(breadth_db):
    with breadth_db.connect() as conn:
        b = mb.compute_breadth(conn)
    assert b["available"] is True and b["as_of"] == "2026-06-02"
    assert b["universe_count"] == 4
    # latest mom_12m 0.35/0.25/-0.15/0.0 → 2 of 4 positive
    assert b["pct_positive_mom_12m"] == 50.0
    # score_momentum 72/62/28/38 → median 50
    assert b["median_score_momentum"] == 50.0


def test_compute_sector_rotation(breadth_db):
    with breadth_db.connect() as conn:
        r = mb.compute_sector_rotation(conn)
    assert r["available"] is True
    # Technology (median score_momentum 67) leads Energy (33)
    assert r["leading"][0] == "Technology"
    assert "Energy" in r["lagging"]
    tech = next(s for s in r["sectors"] if s["sector"] == "Technology")
    assert tech["rank"] == 1 and tech["pct_positive_mom_12m"] == 100.0


def test_market_pulse_includes_breadth_and_rotation(breadth_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: breadth_db)
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime",
        lambda conn=None: {"asof_date": "2026-06-02", "regime": "expansion",
                           "recession_prob": 0.2, "expansion_score": 60, "rate_trend": "stable",
                           "active_signals": []})
    out = ct._market_pulse({})
    assert out["available"] is True and out["regime"] == "expansion"
    assert out["breadth"]["pct_positive_mom_12m"] == 50.0
    assert out["rotation"]["leading"][0] == "Technology"


def test_market_pulse_breadth_only_when_no_regime(breadth_db, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: breadth_db)
    monkeypatch.setattr("app.engines.macro_regime.get_latest_regime", lambda conn=None: None)
    out = ct._market_pulse({})
    assert out["available"] is True            # breadth/rotation still make it available
    assert "regime" not in out and "breadth" in out
