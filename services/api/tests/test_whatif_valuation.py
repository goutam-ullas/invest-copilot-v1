"""Interactive Valuation Phase 5 — copilot `whatif_valuation` tool.

The tool maps a natural-language clause → grounded DCF assumption deltas,
CLAMPS them to the slider caution bands, reprices through the SAME
`compute_blend` service the canvas uses, and returns a one-line answer + the
structured `overrides` the canvas pre-applies.

We monkeypatch the LLM mapper (`_map_whatif_clause`) so the test is
deterministic, and mock `_project_scenario` (mirroring the reassume test in
test_valuation_blend.py) so no real historicals are needed.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import copilot_tools


_ANALYST_W = {"dcf": 0.30, "forward_pe": 0.25, "peer": 0.15, "consensus_pt": 0.30, "peg": 0.0}
_PERSISTED = {"bear": 90.0, "base": 115.0, "bull": 150.0}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    # analyst_research is PG-only (information_schema-gated) and not created by
    # the SQLite migration path — create the minimal shape the tool reads.
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, "
            "conviction REAL, target_range TEXT, checklist_json TEXT, thesis_json TEXT)"
        ))
        ck = {
            "modeling_frame": {"valuation_method_weights": _ANALYST_W},
            "per_scenario_method_prices_full": {
                "bear": {"dcf_price": 80, "forward_pe_price": 95, "peer_price": 70,
                         "consensus_pt_price": 100, "optionality_added": 0.0},
                "base": {"dcf_price": 100, "forward_pe_price": 120, "peer_price": 90,
                         "consensus_pt_price": 130, "optionality_added": 0.0},
                "bull": {"dcf_price": 140, "forward_pe_price": 160, "peer_price": 120,
                         "consensus_pt_price": 175, "optionality_added": 0.0},
            },
            "per_scenario_blended_prices": _PERSISTED,
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
            "per_scenario_assumptions": {
                "bear": {"growth_cagr": 0.04, "margin_y5": 0.18, "rationale": "demand softens"},
                "base": {"growth_cagr": 0.14, "margin_y5": 0.24, "rationale": "steady"},
                "bull": {"growth_cagr": 0.22, "margin_y5": 0.30, "rationale": "AI tailwind"},
            },
            "narrative_sensitivity": [
                {"name": "Datacenter rev growth FY27", "direction": "down",
                 "magnitude_dollar": -25.0, "mechanism": "stall slows the top line materially"},
                {"name": "Software attach rate", "direction": "up",
                 "magnitude_dollar": 12.0, "mechanism": "higher attach lifts margins"},
            ],
        }
        conn.execute(
            text("INSERT INTO analyst_research "
                 "(symbol, model_version, run_ts, view, conviction, target_range, checklist_json, thesis_json) "
                 "VALUES (:s, :mv, :ts, :v, :c, :tr, :ck, :th)"),
            {"s": "TEST", "mv": "lead_analyst:v1", "ts": "2026-06-01T00:00:00Z",
             "v": "POSITIVE", "c": 72,
             "tr": json.dumps({"target_low": 90, "target_base": 115, "target_high": 150}),
             "ck": json.dumps(ck), "th": json.dumps({"thesis": "Solid franchise."})},
        )
        conn.execute(
            text("INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
                 "VALUES (:s, 'us', :ts, :c, :v)"),
            {"s": "TEST", "ts": "2026-06-01T00:00:00Z", "c": 110.0, "v": 1000},
        )

    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def _mock_dcf(monkeypatch):
    """Mock the DCF projection so reassume needs no real historicals — with
    overrides → 120, baseline → 100 (a +20% edit), mirroring test_valuation_blend."""
    import app.engines.forward_model as fm
    import app.engines.consensus_engine as ce

    monkeypatch.setattr(fm, "_extract_historical", lambda symbol, conn: {"ok": True})
    monkeypatch.setattr(fm, "_compute_wacc", lambda symbol, conn, mc: {"wacc": 0.09})
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda symbol: None)
    monkeypatch.setattr(
        fm, "_project_scenario",
        lambda **kw: {"implied_price": 120.0 if kw.get("assumptions") else 100.0},
    )


def test_whatif_clamps_out_of_band_delta(db_engine, monkeypatch):
    """A hallucinated growth of 50% is clamped to the slider cap (40%) before it
    can reach the blend, and the tool returns a coherent answer + overrides."""
    _mock_dcf(monkeypatch)
    # Mapper returns an OUT-OF-BAND growth (0.50 > 0.40 cap) plus an in-band margin.
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {
            "target_scenario": "base",
            "assumption_deltas": {"revenue_growth_cagr": 0.50, "margin_y5": 0.22},
            "method_weight_overrides": {},
            "probability_overrides": {},
            "rationale": "Clause implies stronger growth.",
            "interpretation": "Base growth lifted toward the bull path.",
        },
    )

    out = copilot_tools.run_tool(
        "whatif_valuation",
        {"symbol": "TEST", "clause": "AI demand explodes"},
        user_id=None,  # None → wallet gate skipped
    )
    assert out["ok"] is True, out
    r = out["result"]
    assert r["type"] == "whatif_valuation"
    assert r["ok"] is True
    # CLAMPED: 0.50 → 0.40 (the slider cap), margin passes through unchanged.
    assert r["overrides"]["deltas"]["revenue_growth_cagr"] == pytest.approx(0.40)
    assert r["overrides"]["deltas"]["margin_y5"] == pytest.approx(0.22)
    assert r["overrides"]["scenario"] == "base"
    assert isinstance(r["overrides"]["label"], str) and "what-if" in r["overrides"]["label"]
    # Coherent answer + numeric repricing.
    assert isinstance(r["answer"], str) and "$" in r["answer"]
    assert isinstance(r["new_expected"], (int, float))
    assert isinstance(r["prior_expected"], (int, float))
    # Growth/margin up → value up vs the analyst base.
    assert r["new_expected"] > r["prior_expected"]
    # Verdict bundle for the canvas is attached.
    assert r["verdict"] and r["verdict"]["symbol"] == "TEST"


def test_whatif_clamps_low_wacc(db_engine, monkeypatch):
    """An absurd 1% WACC is clamped up to the 5% floor."""
    _mock_dcf(monkeypatch)
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {
            "target_scenario": "base",
            "assumption_deltas": {"wacc_override": 0.01, "terminal_growth": 0.99},
            "method_weight_overrides": {},
            "probability_overrides": {},
            "rationale": "x", "interpretation": "y",
        },
    )
    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "TEST", "clause": "rates collapse"}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True
    assert r["overrides"]["deltas"]["wacc_override"] == pytest.approx(0.05)  # floor
    assert r["overrides"]["deltas"]["terminal_growth"] == pytest.approx(0.05)  # cap


def test_whatif_no_mappable_change(db_engine, monkeypatch):
    """When the mapper returns no concrete change, the tool refuses gracefully
    rather than fabricating a reprice."""
    _mock_dcf(monkeypatch)
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {
            "target_scenario": "base",
            "assumption_deltas": {},
            "method_weight_overrides": {},
            "probability_overrides": {},
            "rationale": "", "interpretation": "",
        },
    )
    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "TEST", "clause": "what about the weather"}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is False
    assert r["error"] == "no_mappable_change"


def test_whatif_no_verdict_on_file(db_engine, monkeypatch):
    """Unknown symbol → friendly 'analyze it first', not a crash."""
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {"assumption_deltas": {"margin_y5": 0.3}},
    )
    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "NOPE", "clause": "growth stalls"}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is False
    assert r["reason"] == "no_recent_verdict"


def test_whatif_probability_only_clause(db_engine, monkeypatch):
    """A likelihood-shifting clause routes through reprobability (no DCF run)
    and still produces a coherent expected-value move."""
    monkeypatch.setattr(
        copilot_tools, "_map_whatif_clause",
        lambda clause, symbol, context: {
            "target_scenario": "bear",
            "assumption_deltas": {},
            "method_weight_overrides": {},
            "probability_overrides": {"bull": 0.1, "base": 0.3, "bear": 0.6},
            "rationale": "Recession risk rises.",
            "interpretation": "Bear case becomes the most likely outcome.",
        },
    )
    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "TEST", "clause": "recession becomes likely"}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True
    assert r["overrides"]["probabilities"]["bear"] == pytest.approx(0.6)
    # Bear-weighted odds drag the expected value BELOW the prior (balanced) one.
    assert r["new_expected"] < r["prior_expected"]
