"""XE UX Phase B — engine-native copilot interrogation + chat-edit reroute.

The 5 explain_* tools read the STORED Expectations-Engine checklist (no re-run,
no LLM) and answer in natural language, price-faithful to the Brief panel. The
NL what-if reroute (whatif_valuation → engine driver reprice) is ship-dark
behind XE_BRIEF_TOOLS / XE_REPRICE_ENABLED; with the flags off it must be
byte-identical to the legacy LA path.

We seed one engine-authored analyst_research row (model_version=
'expectations_engine:v1') in the EXACT checklist shape the engine pipeline
writes (stress_summary / driver_posteriors / p_exceed / expected_return /
scenarios / variant_perception / p_beat_sector_pct), and monkeypatch the LLM
mapper for the reroute test so it's deterministic.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import copilot_tools


_ENGINE_CK = {
    "engine": "expectations_engine:v1",
    "variant_perception": "The price implies ~18% sustained growth the base rates don't support.",
    "expected_return": {"carry": 0.01, "fundamental": 0.06, "rerating": -0.02,
                        "expected_return": 0.05},
    "stress_summary": {
        "fair_value_p10": 90.0, "fair_value_p50": 120.0, "fair_value_p90": 165.0,
        "expected_price": 120.0, "spot": 110.0,
    },
    "driver_posteriors": {
        "growth_y1": {"mean": 0.14, "sd": 0.05},
        "growth_2_5": {"mean": 0.11, "sd": 0.06},
        "margin": {"mean": 0.28, "sd": 0.03},
        "terminal": {"mean": 0.025, "sd": 0.004},
    },
    "p_exceed": {"growth_y1": 0.42, "growth_2_5": 0.38, "margin": 0.55},
    "p_beat_sector_pct": 63.0,
    "scenarios": [
        {"kind": "bear", "band": "p10", "probability": 0.25, "fair_value": 90.0,
         "upside_pct": -0.18, "dominant_driver": "growth_2_5",
         "driver_readout": "growth fades to 6%",
         "trigger": {"metric": "revenue_growth_yoy", "comparator": "below",
                     "threshold": 8.0, "unit": "pct", "deadline": "2026-10-31",
                     "rationale": "a sub-8% print confirms the fade"}},
        {"kind": "base", "band": "p50", "probability": 0.50, "fair_value": 120.0,
         "upside_pct": 0.09, "dominant_driver": "margin",
         "driver_readout": "margins hold at 28%", "trigger": {}},
        {"kind": "bull", "band": "p90", "probability": 0.25, "fair_value": 165.0,
         "upside_pct": 0.50, "dominant_driver": "growth_2_5",
         "driver_readout": "growth re-accelerates",
         "trigger": {"metric": "revenue_growth_yoy", "comparator": "above",
                     "threshold": 20.0, "unit": "pct", "deadline": "2027-01-31"}},
    ],
    "narrative": {"available": True, "thesis": "Base rates don't support the implied growth.",
                  "pre_mortem": "If the datacenter cycle rolls, the fade comes fast."},
}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, "
            "conviction REAL, upside_pct REAL, target_range TEXT, "
            "checklist_json TEXT, thesis_json TEXT)"
        ))
        conn.execute(
            text("INSERT INTO analyst_research "
                 "(symbol, model_version, run_ts, view, conviction, upside_pct, checklist_json) "
                 "VALUES (:s, :mv, :ts, :v, :c, :u, :ck)"),
            {"s": "NVDA", "mv": "expectations_engine:v1", "ts": "2026-07-01T00:00:00Z",
             "v": "POSITIVE", "c": 63, "u": 0.09, "ck": json.dumps(_ENGINE_CK)},
        )
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    # The explain_* tools are ship-dark: run_tool no-ops them (and they are hidden
    # from the chat agent) unless the XE flag is on. Enable it so these tests can
    # exercise the tool behaviour; the OFF-behaviour tests delenv it explicitly.
    monkeypatch.setenv("XE_BRIEF_TOOLS", "1")
    return eng


def test_explain_tools_inert_when_flags_off(db_engine, monkeypatch):
    """Ship-dark: with XE_BRIEF_TOOLS/XE_REPRICE_ENABLED off, the 5 explain_*
    tools are NOT advertised to the chat agent and run_tool refuses them — the
    chat surface is byte-identical to before."""
    monkeypatch.delenv("XE_BRIEF_TOOLS", raising=False)
    monkeypatch.delenv("XE_REPRICE_ENABLED", raising=False)
    xe = {"explain_priced_in", "explain_fair_value_distribution",
          "explain_driver_posterior", "explain_return_decomposition",
          "explain_scenario_drivers"}
    advertised = {t["name"] for t in copilot_tools.get_anthropic_tool_definitions()}
    assert not (xe & advertised)  # none advertised
    r = copilot_tools.run_tool("explain_priced_in", {"symbol": "NVDA"}, user_id=None)
    assert r["ok"] is False and "unknown" in r["error"].lower()
    # a non-XE tool is still advertised (only the XE set is hidden)
    assert "get_la_verdict" in advertised or len(advertised) > 20


# ── explain_priced_in ──────────────────────────────────────────────────────
def test_explain_priced_in(db_engine):
    out = copilot_tools.run_tool("explain_priced_in", {"symbol": "NVDA"}, user_id=None)
    assert out["ok"] is True
    r = out["result"]
    assert r["ok"] is True and r["symbol"] == "NVDA"
    assert r["fair_value_p50"] == 120.0 and r["spot"] == 110.0
    # gap = (120-110)/110 ≈ +0.0909
    assert r["fv_vs_spot_gap"] == pytest.approx(0.0909, abs=1e-3)
    assert r["p_beat_sector_pct"] == 63.0
    assert isinstance(r["answer"], str) and r["answer"]


def test_explain_priced_in_no_engine_row(db_engine):
    out = copilot_tools.run_tool("explain_priced_in", {"symbol": "AAPL"}, user_id=None)
    r = out["result"]
    assert r["ok"] is False and r["reason"] == "no_engine_row"
    assert "AAPL" in r["answer"]


# ── explain_fair_value_distribution ────────────────────────────────────────
def test_explain_fair_value_distribution(db_engine):
    out = copilot_tools.run_tool("explain_fair_value_distribution", {"symbol": "NVDA"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True
    assert r["quantiles"] == {"p10": 90.0, "p50": 120.0, "p90": 165.0}
    # width = (165-90)/120 = 0.625
    assert r["width_of_base"] == pytest.approx(0.625, abs=1e-3)
    # downside = (90-110)/110 ≈ -0.1818 ; upside = (165-110)/110 = 0.5
    assert r["downside_pct"] == pytest.approx(-0.1818, abs=1e-3)
    assert r["upside_pct"] == pytest.approx(0.5, abs=1e-3)
    assert r["p_beat_sector_pct"] == 63.0


# ── explain_driver_posterior ───────────────────────────────────────────────
def test_explain_driver_posterior_growth_alias(db_engine):
    # "growth" → growth_2_5
    out = copilot_tools.run_tool(
        "explain_driver_posterior", {"symbol": "NVDA", "driver": "growth"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True and r["driver"] == "growth_2_5"
    assert r["posterior"]["mean"] == pytest.approx(0.11)
    assert r["p_exceed"] == pytest.approx(0.38)


def test_explain_driver_posterior_margin(db_engine):
    out = copilot_tools.run_tool(
        "explain_driver_posterior", {"symbol": "NVDA", "driver": "operating margin"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True and r["driver"] == "margin"
    assert r["posterior"]["mean"] == pytest.approx(0.28)


def test_explain_driver_posterior_missing_driver(db_engine):
    out = copilot_tools.run_tool("explain_driver_posterior", {"symbol": "NVDA"}, user_id=None)
    r = out["result"]
    assert r["ok"] is False and r["error"] == "driver required"


# ── explain_return_decomposition ───────────────────────────────────────────
def test_explain_return_decomposition(db_engine):
    out = copilot_tools.run_tool("explain_return_decomposition", {"symbol": "NVDA"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True
    er = r["expected_return"]
    assert er["carry"] == pytest.approx(0.01)
    assert er["fundamental"] == pytest.approx(0.06)
    assert er["rerating"] == pytest.approx(-0.02)
    assert er["expected_return"] == pytest.approx(0.05)


# ── explain_scenario_drivers ───────────────────────────────────────────────
def test_explain_scenario_drivers_all(db_engine):
    out = copilot_tools.run_tool("explain_scenario_drivers", {"symbol": "NVDA"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True
    kinds = {s["kind"] for s in r["scenarios"]}
    assert kinds == {"bear", "base", "bull"}
    bear = next(s for s in r["scenarios"] if s["kind"] == "bear")
    assert bear["fair_value"] == 90.0
    assert bear["trigger"]["metric"] == "revenue_growth_yoy"


def test_explain_scenario_drivers_focus_bear(db_engine):
    out = copilot_tools.run_tool(
        "explain_scenario_drivers", {"symbol": "NVDA", "scenario": "bear"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True
    assert len(r["scenarios"]) == 1 and r["scenarios"][0]["kind"] == "bear"


# ── engine whatif reroute (ship-dark gating) ───────────────────────────────
def test_engine_whatif_off_falls_to_legacy(db_engine, monkeypatch):
    """Flags OFF → the engine reroute does NOT fire; whatif_valuation reads the
    LA path (no engine row for lead_analyst:v1 here → no_recent_verdict)."""
    monkeypatch.delenv("XE_BRIEF_TOOLS", raising=False)
    monkeypatch.delenv("XE_REPRICE_ENABLED", raising=False)
    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "NVDA", "clause": "margins compress"}, user_id=None)
    r = out["result"]
    # Legacy path: no lead_analyst:v1 row for NVDA → refuses gracefully.
    assert r["ok"] is False and r["reason"] == "no_recent_verdict"
    assert not r.get("engine")


def test_engine_whatif_on_reroutes(db_engine, monkeypatch):
    """Flags ON + engine row present → whatif reroutes to the engine bridge, maps
    the clause to engine drivers, and reprices the MC-DCF."""
    monkeypatch.setenv("XE_BRIEF_TOOLS", "1")
    monkeypatch.setenv("XE_REPRICE_ENABLED", "1")
    # Deterministic mapper: margins compress → lower margin (LA key margin_y5).
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {
            "target_scenario": "bear",
            "assumption_deltas": {"margin_y5": 0.20},
            "rationale": "Compression clause.",
            "interpretation": "Margin cut to 20%.",
        },
    )
    # Stub the bridge so the test doesn't need a real prior — verify the reroute
    # wiring translates margin_y5 → margin and hands back a user distribution.
    from app.engines.expectations import driver_reprice as DR

    def _fake_reprice(sym, overrides, **kw):
        assert overrides == {"margin": 0.20}, overrides  # LA→engine remap worked
        return {
            "ok": True, "invertible": True, "symbol": sym,
            "applied_overrides": {"margin": 0.20},
            "clamped": {}, "sigma_distance": {"margin": -2.6},
            "spot": 110.0,
            "dawo": {"quantiles": {"p10": 90.0, "p50": 120.0, "p90": 165.0}},
            "user": {"quantiles": {"p10": 78.0, "p50": 101.0, "p90": 140.0},
                     "expected_return": {"expected_return": 0.01}},
            "deltas": {"p50_pct": -0.158, "upside_pct": -0.082},
        }

    monkeypatch.setattr(DR, "reprice_with_driver_adjustments", _fake_reprice)

    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "NVDA", "clause": "margins compress"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True and r.get("engine") is True
    assert r["overrides"]["engine"] is True
    assert r["overrides"]["driver_overrides"] == {"margin": 0.20}
    assert r["prior_expected"] == 120.0 and r["new_expected"] == 101.0
    assert r["user_distribution"]["quantiles"]["p50"] == 101.0
    assert isinstance(r["answer"], str) and "$" in r["answer"]


def test_engine_whatif_ship_dark_bridge(db_engine, monkeypatch):
    """Reroute fires (XE_BRIEF_TOOLS on) but the bridge is ship-dark
    (XE_REPRICE_ENABLED off) → graceful note, overrides still returned for the
    sliders to pre-apply."""
    monkeypatch.setenv("XE_BRIEF_TOOLS", "1")
    monkeypatch.delenv("XE_REPRICE_ENABLED", raising=False)  # bridge → ship_dark
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {
            "target_scenario": "base",
            "assumption_deltas": {"revenue_growth_cagr": 0.08},
            "interpretation": "Growth cut to 8%.",
        },
    )
    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "NVDA", "clause": "growth stalls"}, user_id=None)
    r = out["result"]
    assert r["ok"] is True and r.get("engine") is True
    assert r["reason"] == "ship_dark"
    # growth (LA revenue_growth_cagr) → engine growth_2_5
    assert r["overrides"]["driver_overrides"] == {"growth_2_5": 0.08}


def test_engine_tools_registered():
    names = {t["name"] for t in copilot_tools.TOOLS}
    for n in ("explain_priced_in", "explain_fair_value_distribution",
              "explain_driver_posterior", "explain_return_decomposition",
              "explain_scenario_drivers"):
        assert n in names
