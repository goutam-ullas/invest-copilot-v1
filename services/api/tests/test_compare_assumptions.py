"""M2.2 round-trip — copilot `compare_my_assumptions` tool.

The user imports their own model / edited memo; the advisor extracts their
assumptions and passes them here. The tool clamps to the same safe bands as
whatif, diffs vs the analyst base case, and reprices the base scenario through
the SAME `compute_blend` engine. We mock `_project_scenario` (mirroring
test_valuation_blend / test_whatif_valuation) so no real historicals are needed.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import copilot_tools


_ANALYST_W = {"dcf": 0.30, "forward_pe": 0.25, "peer": 0.15, "consensus_pt": 0.30, "peg": 0.0}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, "
            "conviction REAL, target_range TEXT, checklist_json TEXT, thesis_json TEXT)"
        ))
        ck = {
            "modeling_frame": {"valuation_method_weights": _ANALYST_W},
            "expected_price": 115.0,
            "per_scenario_method_prices_full": {
                "bear": {"dcf_price": 80, "forward_pe_price": 95, "peer_price": 70,
                         "consensus_pt_price": 100, "optionality_added": 0.0},
                "base": {"dcf_price": 100, "forward_pe_price": 120, "peer_price": 90,
                         "consensus_pt_price": 130, "optionality_added": 0.0},
                "bull": {"dcf_price": 140, "forward_pe_price": 160, "peer_price": 120,
                         "consensus_pt_price": 175, "optionality_added": 0.0},
            },
            "per_scenario_blended_prices": {"bear": 90.0, "base": 115.0, "bull": 150.0},
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
            # Base keys here MUST be ones _get_la_verdict extracts into
            # base_assumptions (growth/margin/wacc/terminal_growth/exit_multiple).
            "per_scenario_assumptions": {
                "base": {"growth": 0.14, "margin": 0.24, "wacc": 0.10,
                         "terminal_growth": 0.025, "exit_multiple": 25, "rationale": "steady"},
            },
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
    """Mock DCF so reassume needs no historicals: overrides → 120, baseline → 100."""
    import app.engines.forward_model as fm
    import app.engines.consensus_engine as ce
    monkeypatch.setattr(fm, "_extract_historical", lambda symbol, conn: {"ok": True})
    monkeypatch.setattr(fm, "_compute_wacc", lambda symbol, conn, mc: {"wacc": 0.09})
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda symbol: None)
    monkeypatch.setattr(
        fm, "_project_scenario",
        lambda **kw: {"implied_price": 120.0 if kw.get("assumptions") else 100.0},
    )


def test_compare_diffs_and_reprices(db_engine, monkeypatch):
    """User raises growth above the analyst base → captured as a diff and the
    base scenario reprices higher."""
    _mock_dcf(monkeypatch)
    out = copilot_tools.run_tool(
        "compare_my_assumptions",
        {"symbol": "TEST", "user_assumptions": {"revenue_growth_cagr": 0.30}},
        user_id=None,
    )
    assert out["ok"] is True, out
    r = out["result"]
    assert r["type"] == "compare_my_assumptions"
    assert r["ok"] is True
    assert r["matches"] is False
    assert len(r["diffs"]) == 1
    d = r["diffs"][0]
    assert d["key"] == "revenue_growth_cagr"
    assert d["analyst_value"] == pytest.approx(0.14)
    assert d["your_value"] == pytest.approx(0.30)
    assert d["direction"] == "higher"
    # repriced via compute_blend; new > analyst since the DCF lifts
    assert isinstance(r["new_expected"], (int, float))
    assert isinstance(r["analyst_expected"], (int, float))
    assert r["new_expected"] > r["analyst_expected"]
    assert r["overrides"]["scenario"] == "base"
    assert r["overrides"]["deltas"]["revenue_growth_cagr"] == pytest.approx(0.30)
    assert "$" in r["answer"]


def test_compare_clamps_out_of_band(db_engine, monkeypatch):
    """A hallucinated 50% growth is clamped to the 40% slider cap before diffing."""
    _mock_dcf(monkeypatch)
    out = copilot_tools.run_tool(
        "compare_my_assumptions",
        {"symbol": "TEST", "user_assumptions": {"revenue_growth_cagr": 0.50}},
        user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True
    assert r["diffs"][0]["your_value"] == pytest.approx(0.40)
    assert r["overrides"]["deltas"]["revenue_growth_cagr"] == pytest.approx(0.40)


def test_compare_no_material_change(db_engine, monkeypatch):
    """User values equal to the analyst base → matches=True, no reprice."""
    _mock_dcf(monkeypatch)
    out = copilot_tools.run_tool(
        "compare_my_assumptions",
        {"symbol": "TEST", "user_assumptions": {"revenue_growth_cagr": 0.14, "margin_y5": 0.24}},
        user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True
    assert r["matches"] is True
    assert r["diffs"] == []
    assert r["new_expected"] == r["analyst_expected"]


def test_compare_no_verdict_on_file(db_engine, monkeypatch):
    out = copilot_tools.run_tool(
        "compare_my_assumptions",
        {"symbol": "NOPE", "user_assumptions": {"revenue_growth_cagr": 0.2}},
        user_id=None,
    )
    r = out["result"]
    assert r["ok"] is False
    assert r["reason"] == "no_recent_verdict"


def test_compare_requires_assumptions(db_engine, monkeypatch):
    out = copilot_tools.run_tool(
        "compare_my_assumptions", {"symbol": "TEST", "user_assumptions": {}}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is False
    assert r["error"] == "no_assumptions"
