"""In-app 'Compare to Dawo' route — POST /engines/valuation/compare.

A thin wrapper over the same `_compare_my_assumptions` engine the chat tool and
the Excel round-trip use (covered by test_compare_assumptions.py), so these tests
focus on the wrapper's own behavior: it returns the compare shape directly
(ModelDiffCard contract), persists nothing by default, and when asked to save
does NOT clobber the user's saved method weights / probabilities.

We call the route function directly (bypassing the require_plan dependency) and
reuse the verdict-on-file + mocked-DCF setup from test_compare_assumptions.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.routes.engines import compare_assumptions_route, CompareAssumptionsRequest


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
    # The route runs behind require_plan("pro") in prod, so the wallet coverage
    # gate always passes there. The test user isn't Pro in the billing tables, so
    # disable the wallet kill-switch to mirror the Pro-gated production path.
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "0")
    import app.engines.forward_model as fm
    import app.engines.consensus_engine as ce
    monkeypatch.setattr(fm, "_extract_historical", lambda symbol, conn: {"ok": True})
    monkeypatch.setattr(fm, "_compute_wacc", lambda symbol, conn, mc: {"wacc": 0.09})
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda symbol: None)
    monkeypatch.setattr(
        fm, "_project_scenario",
        lambda **kw: {"implied_price": 120.0 if kw.get("assumptions") else 100.0},
    )


def test_route_returns_diff_shape_directly(db_engine, monkeypatch):
    """Route returns the compare result directly (not run_tool's {ok,result})."""
    _mock_dcf(monkeypatch)
    r = compare_assumptions_route(
        CompareAssumptionsRequest(symbol="test", assumptions={"revenue_growth_cagr": 0.30}),
        user_id="u1",
    )
    assert r["type"] == "compare_my_assumptions"
    assert r["ok"] is True
    assert r["matches"] is False
    assert len(r["diffs"]) == 1
    assert r["diffs"][0]["key"] == "revenue_growth_cagr"
    assert r["new_expected"] > r["analyst_expected"]


def test_route_no_material_change(db_engine, monkeypatch):
    """Assumptions equal to the analyst base → matches=True, no reprice."""
    _mock_dcf(monkeypatch)
    r = compare_assumptions_route(
        CompareAssumptionsRequest(symbol="TEST", assumptions={"revenue_growth_cagr": 0.14}),
        user_id="u1",
    )
    assert r["ok"] is True
    assert r["matches"] is True
    assert r["diffs"] == []
    assert r["new_expected"] == r["analyst_expected"]


def test_route_does_not_persist_by_default(db_engine, monkeypatch):
    """save defaults off — Compare is informational, writes nothing."""
    from app.engines.valuation_edits import get_valuation_edits
    _mock_dcf(monkeypatch)
    compare_assumptions_route(
        CompareAssumptionsRequest(symbol="TEST", assumptions={"revenue_growth_cagr": 0.30}),
        user_id="u1",
    )
    assert get_valuation_edits("u1", "TEST") is None


def test_route_save_preserves_weights_and_probabilities(db_engine, monkeypatch):
    """save=True persists the base assumptions WITHOUT clobbering previously saved
    method weights / probabilities (save_valuation_edits replaces the whole row)."""
    from app.engines.valuation_edits import save_valuation_edits, get_valuation_edits
    _mock_dcf(monkeypatch)

    # Pre-existing saved model: custom weights + probabilities, no assumptions yet.
    weights = {"dcf": 0.5, "forward_pe": 0.5}
    probs = {"bull": 0.3, "base": 0.5, "bear": 0.2}
    save_valuation_edits("u1", "TEST", method_weights=weights, probabilities=probs)

    compare_assumptions_route(
        CompareAssumptionsRequest(symbol="TEST", assumptions={"revenue_growth_cagr": 0.30}, save=True),
        user_id="u1",
    )

    saved = get_valuation_edits("u1", "TEST")
    assert saved is not None
    assert saved["method_weights"] == weights          # not clobbered
    assert saved["probabilities"] == probs              # not clobbered
    assert saved["assumptions"] == {"base": {"revenue_growth_cagr": 0.30}}  # per-scenario shape
