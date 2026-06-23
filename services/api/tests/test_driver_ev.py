"""Catalyst-probability "your view" — the EV overlay, the /valuation/driver-compare
route, and the NL compose path in whatif_valuation.

your_view = published + Σ (user_prob − baseline_prob) × magnitude_dollar
(anchored: no edits → your_view == published). The overlay is incremental and
disjoint from the DCF reprice, so DCF + driver edits layer without double-counting.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.driver_ev import compute_driver_ev_view, band_to_prob, coerce_prob


_DRIVERS = [
    {"name": "Saudi sovereign AI funding", "direction": "up", "magnitude_dollar": 28.0,
     "mechanism": "Sovereign AI capex underwrites datacenter demand.", "source": "opportunity",
     "probability_band": "high", "probability": 0.6},
    {"name": "Export control tightening", "direction": "down", "magnitude_dollar": -15.0,
     "mechanism": "New BIS rules curb advanced GPU shipments.", "source": "risk_factor",
     "probability_band": "medium", "probability": 0.4},
]


# --- pure overlay math -------------------------------------------------------

def test_band_and_coerce_helpers():
    assert band_to_prob("high") == 0.8
    assert band_to_prob(None) == 0.5
    assert coerce_prob(0.2) == 0.2
    assert coerce_prob(20) == 0.2          # percent-style accepted (20 → 0.20)
    assert coerce_prob("nope") is None
    assert coerce_prob(150) is None        # out of percent range too
    assert coerce_prob(-0.1) is None


def test_zero_edits_anchors_to_published():
    r = compute_driver_ev_view(182.0, _DRIVERS, {})
    assert r["ok"] is True
    assert r["matches"] is True
    assert r["your_view"] == pytest.approx(182.0)


def test_lowering_up_driver_lowers_view():
    # Saudi funding 0.6 → 0.2 on +$28 magnitude: (0.2-0.6)*28 = -11.2
    r = compute_driver_ev_view(182.0, _DRIVERS, {"Saudi sovereign AI funding": 0.2})
    assert r["matches"] is False
    assert r["total_delta"] == pytest.approx(-11.2)
    assert r["your_view"] == pytest.approx(170.8)
    assert r["diffs"][0]["contribution"] == pytest.approx(-11.2)
    assert r["diffs"][0]["direction"] == "lower"


def test_raising_down_driver_lowers_view():
    # Export control 0.4 → 0.8 on −$15: (0.8-0.4)*-15 = -6.0
    r = compute_driver_ev_view(182.0, _DRIVERS, {"export control tightening": 0.8})
    assert r["your_view"] == pytest.approx(176.0)


def test_unknown_driver_ignored_and_baseline_backfill():
    drivers = [{"name": "No prob driver", "direction": "up", "magnitude_dollar": 10.0,
                "mechanism": "x", "source": "opportunity"}]  # no probability/band → 0.5
    r = compute_driver_ev_view(100.0, drivers, {"nonexistent": 0.9, "No prob driver": 1.0})
    # only the known driver contributes: (1.0-0.5)*10 = 5
    assert r["your_view"] == pytest.approx(105.0)


def test_no_published_price_graceful():
    r = compute_driver_ev_view(None, _DRIVERS, {"Saudi sovereign AI funding": 0.2})
    assert r["ok"] is False


# --- the /valuation/driver-compare route -------------------------------------

@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    ck = {
        "modeling_frame": {"valuation_method_weights": {"dcf": 0.3, "forward_pe": 0.3, "peer": 0.2, "consensus_pt": 0.2}},
        # Real rows store the blended expected under stress_summary (not top-level)
        # — exercises the resolver in the route + the whatif driver-only path.
        "stress_summary": {"expected_price": 182.0},
        "narrative_sensitivity": _DRIVERS,
    }
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, view TEXT, "
            "conviction REAL, target_range TEXT, checklist_json TEXT, thesis_json TEXT)"
        ))
        conn.execute(
            text("INSERT INTO analyst_research (symbol, model_version, run_ts, view, conviction, target_range, checklist_json, thesis_json) "
                 "VALUES (:s,'lead_analyst:v1',:ts,'POSITIVE',70,:tr,:ck,:th)"),
            {"s": "TEST", "ts": "2026-06-01T00:00:00Z",
             "tr": json.dumps({"target_base": 182}), "ck": json.dumps(ck), "th": json.dumps({"thesis": "x"})},
        )
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def test_route_reprices_and_returns_diff_contract(db_engine):
    from app.routes.engines import driver_compare_route, DriverCompareRequest
    r = driver_compare_route(
        DriverCompareRequest(symbol="test", driver_overrides={"Saudi sovereign AI funding": 0.2}),
        user_id="u1",
    )
    assert r["ok"] is True
    assert r["analyst_expected"] == pytest.approx(182.0)
    assert r["new_expected"] == pytest.approx(170.8)
    assert r["diffs"][0]["key"] == "Saudi sovereign AI funding"
    assert r["diffs"][0]["contribution"] == pytest.approx(-11.2)
    assert "$" in r["answer"]


def test_route_no_verdict_graceful(db_engine):
    from app.routes.engines import driver_compare_route, DriverCompareRequest
    r = driver_compare_route(
        DriverCompareRequest(symbol="NOPE", driver_overrides={"x": 0.2}), user_id="u1",
    )
    assert r["ok"] is False
    assert r["reason"] == "no_recent_verdict"


# --- NL compose: driver-only skips compute_blend; DCF+driver layers ----------

def test_whatif_driver_only_skips_blend(db_engine, monkeypatch):
    from app.engines import copilot_tools
    import app.engines.valuation_blend as vb

    # Driver-only clause → no DCF/weights/probs.
    monkeypatch.setattr(copilot_tools, "_map_whatif_clause",
                        lambda clause, symbol, context: {"driver_probability_overrides": {"Saudi sovereign AI funding": 0.2}})

    called = {"n": 0}
    def _boom(*a, **k):
        called["n"] += 1
        raise AssertionError("compute_blend must NOT run for a driver-only what-if")
    monkeypatch.setattr(vb, "compute_blend", _boom)

    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "TEST", "clause": "lower the Saudi funding odds to 20%"}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True, r
    assert called["n"] == 0
    # published 182 + (0.2-0.6)*28 = 170.8
    assert r["new_expected"] == pytest.approx(170.8)
    assert r["prior_expected"] == pytest.approx(182.0)
    assert r["driver_contributions"]


def test_whatif_dcf_plus_driver_layers_without_double_count(db_engine, monkeypatch):
    from app.engines import copilot_tools
    import app.engines.valuation_blend as vb

    # Clause maps to BOTH a DCF delta and a driver-odds change.
    monkeypatch.setattr(copilot_tools, "_map_whatif_clause",
                        lambda clause, symbol, context: {
                            "target_scenario": "base",
                            "assumption_deltas": {"revenue_growth_cagr": 0.30},
                            "driver_probability_overrides": {"Saudi sovereign AI funding": 0.2},
                        })

    # Stub the blend: reweight (prior) → 182; reassume (post-DCF) → 200.
    def _blend(symbol, mode="reweight", **k):
        return {"ok": True, "display_expected_price": 200.0 if mode == "reassume" else 182.0}
    monkeypatch.setattr(vb, "compute_blend", _blend)

    out = copilot_tools.run_tool(
        "whatif_valuation", {"symbol": "TEST", "clause": "higher growth and lower Saudi odds"}, user_id=None,
    )
    r = out["result"]
    assert r["ok"] is True, r
    # Overlay layers on the POST-DCF expected (200), not the published 182:
    # 200 + (0.2-0.6)*28 = 188.8  (no double count)
    assert r["new_expected"] == pytest.approx(188.8)
