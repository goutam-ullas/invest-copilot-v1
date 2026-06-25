"""Interactive Valuation Phase 1 — POST /engines/valuation/blend.

Verifies the live re-blend reads the analyst's persisted per-method scenario
prices and re-blends via the SAME analyze-time helper, with the anchoring
discipline that makes unchanged weights read EXACTLY the analyst base
(anchor_ratio == 1.0). Pure arithmetic — no model runs.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.analyst_tools import _blend_scenario_valuations, _normalize_method_weights


# Synthetic persisted scenario — base analyst blend computes to 112.5, but we
# deliberately persist 115.0 to simulate analyze-time calibration offset; the
# anchor must reproduce 115.0 (not 112.5) at default weights.
_ANALYST_W = {"dcf": 0.30, "forward_pe": 0.25, "peer": 0.15, "consensus_pt": 0.30, "peg": 0.0}
_BASE_METHODS = {"dcf": 100.0, "forward_pe": 120.0, "peer": 90.0, "consensus_pt": 130.0}
_PERSISTED = {"bear": 90.0, "base": 115.0, "bull": 150.0}


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    # analyst_research is PG-only (information_schema-gated) and not created by
    # the SQLite migration path — create the minimal shape the endpoint reads.
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "symbol TEXT, model_version TEXT, run_ts TEXT, checklist_json TEXT)"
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
            # Catalyst-layer driver — baseline prob 0.5, +$40 if it plays out.
            "narrative_sensitivity": [
                {"name": "AI datacenter ramp", "probability": 0.5, "magnitude_dollar": 40.0},
            ],
        }
        conn.execute(
            text("INSERT INTO analyst_research (symbol, model_version, run_ts, checklist_json) "
                 "VALUES (:s, :mv, :ts, :ck)"),
            {"s": "TEST", "mv": "lead_analyst:v1", "ts": "2026-06-01T00:00:00Z",
             "ck": json.dumps(ck)},
        )
        conn.execute(
            text("INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
                 "VALUES (:s, 'us', :ts, :c, :v)"),
            {"s": "TEST", "ts": "2026-06-01T00:00:00Z", "c": 110.0, "v": 1000},
        )

    monkeypatch.setattr("app.db.get_engine", lambda: eng)

    # Disable plan gating so require_plan('pro') passes for the stub user.
    from app.core.config import settings
    object.__setattr__(settings, "PLAN_GATING_ENABLED", False)

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.auth import require_api_key
    from app.core.user_scope import get_authenticated_user_id

    app.dependency_overrides[require_api_key] = lambda: None
    app.dependency_overrides[get_authenticated_user_id] = lambda: "test-user"

    c = TestClient(app, raise_server_exceptions=False)
    yield c
    app.dependency_overrides.clear()


def test_blend_default_weights_anchors_to_persisted(client):
    """At the analyst's own weights the display reads the persisted base
    exactly (anchor_ratio == 1.0), while blended_price is the recomputed
    live blend."""
    resp = client.post("/engines/valuation/blend", json={"symbol": "TEST"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True

    base = data["per_scenario"]["base"]
    # Live recompute equals the analyze-time helper verbatim.
    expected_live = _blend_scenario_valuations(_BASE_METHODS, weights=_ANALYST_W)["blended_price"]
    assert base["blended_price"] == pytest.approx(expected_live)  # 112.5
    # Anchored display reproduces the PERSISTED value, not the recompute.
    assert base["display_price"] == pytest.approx(_PERSISTED["base"])  # 115.0
    assert data["anchor_ratio_by_scenario"]["base"] == pytest.approx(1.0)
    assert data["weights_used"] == _normalize_method_weights(_ANALYST_W)


def test_blend_reweight_moves_blend_and_display(client):
    """Shifting all weight to DCF blends to the DCF price; the anchored display
    scales the persisted base by the live/analyst ratio."""
    resp = client.post(
        "/engines/valuation/blend",
        json={"symbol": "TEST", "mode": "reweight",
              "method_weights": {"dcf": 1.0, "forward_pe": 0, "peer": 0, "consensus_pt": 0, "peg": 0}},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True

    base = data["per_scenario"]["base"]
    assert base["blended_price"] == pytest.approx(100.0)  # pure DCF
    analyst_blend = _blend_scenario_valuations(_BASE_METHODS, weights=_ANALYST_W)["blended_price"]
    expected_display = _PERSISTED["base"] * (100.0 / analyst_blend)
    assert base["display_price"] == pytest.approx(expected_display, rel=1e-3)
    assert data["anchor_ratio_by_scenario"]["base"] == pytest.approx(100.0 / analyst_blend, rel=1e-3)


def test_blend_reprobability_changes_expected(client):
    """Reprobability mode re-weights the scenario triad into a new expected
    price without any model run."""
    resp = client.post(
        "/engines/valuation/blend",
        json={"symbol": "TEST", "mode": "reprobability",
              "probabilities": {"bull": 0.6, "base": 0.3, "bear": 0.1}},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True
    # Bull-heavy probabilities push the expected price toward the bull display.
    exp = data["display_expected_price"]
    assert exp is not None
    assert exp > _PERSISTED["base"]  # > base since bull-weighted
    assert data["probability_weights"]["bull"] == pytest.approx(0.6)


def test_blend_reassume_moves_dcf_and_anchors_others(client, monkeypatch):
    """reassume re-runs the DCF method for the edited scenario (mocked here so
    the test doesn't need real historicals), applies the live/analyst DCF ratio
    to the PERSISTED dcf price, re-blends, and anchors the display. Unedited
    scenarios stay at the persisted base."""
    import app.engines.forward_model as fm
    import app.engines.consensus_engine as ce

    monkeypatch.setattr(fm, "_extract_historical", lambda symbol, conn: {"ok": True})
    monkeypatch.setattr(fm, "_compute_wacc", lambda symbol, conn, mc: {"wacc": 0.09})
    monkeypatch.setattr(ce, "fetch_consensus_signals", lambda symbol: None)
    # Baseline DCF (no overrides) → 100; with overrides → 120 (a +20% edit).
    monkeypatch.setattr(
        fm, "_project_scenario",
        lambda **kw: {"implied_price": 120.0 if kw.get("assumptions") else 100.0},
    )

    resp = client.post(
        "/engines/valuation/blend",
        json={"symbol": "TEST", "mode": "reassume",
              "scenarios": {"base": {"assumption_overrides": {"margin_y5": 0.30}}}},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True

    analyst_blend = _blend_scenario_valuations(_BASE_METHODS, weights=_ANALYST_W)["blended_price"]  # 112.5
    live_methods = {**_BASE_METHODS, "dcf": 100.0 * (120.0 / 100.0)}  # dcf scaled 1.2 → 120
    live_blend = _blend_scenario_valuations(live_methods, weights=_ANALYST_W)["blended_price"]  # 118.5
    expected_display = _PERSISTED["base"] * (live_blend / analyst_blend)  # ≈ 121.1

    base = data["per_scenario"]["base"]
    assert base["display_price"] == pytest.approx(expected_display, rel=1e-3)
    assert base["display_price"] > _PERSISTED["base"]  # margin up → value up
    # The scenario the user did NOT edit stays anchored at the analyst base.
    assert data["per_scenario"]["bear"]["display_price"] == pytest.approx(_PERSISTED["bear"], rel=1e-3)


def test_blend_empty_driver_overrides_is_byte_identical(client):
    """ANCHOR INVARIANT: the catalyst layer is strictly additive — an absent or
    empty driver_overrides dict must produce EXACTLY today's output (no
    expected-price drift; driver_ev_delta == 0)."""
    base_resp = client.post("/engines/valuation/blend", json={"symbol": "TEST"})
    assert base_resp.status_code == 200, base_resp.text
    base = base_resp.json()

    for empty in (None, {}):
        resp = client.post(
            "/engines/valuation/blend",
            json={"symbol": "TEST", "driver_overrides": empty},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["display_expected_price"] == pytest.approx(base["display_expected_price"])
        assert data["expected_price"] == pytest.approx(base["expected_price"])
        assert data["per_scenario"] == base["per_scenario"]
        assert data.get("driver_ev_delta", 0.0) == pytest.approx(0.0)


def test_blend_driver_overrides_adds_ev_delta(client):
    """With a catalyst override the composed expected price moves by exactly the
    EV delta = (your_prob − baseline_prob) × magnitude, layered on top of the
    blend. Baseline 0.5, your 0.75, magnitude $40 → +$10."""
    base_resp = client.post("/engines/valuation/blend", json={"symbol": "TEST"})
    base_exp = base_resp.json()["display_expected_price"]

    resp = client.post(
        "/engines/valuation/blend",
        json={"symbol": "TEST", "driver_overrides": {"AI datacenter ramp": 0.75}},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["ok"] is True
    # (0.75 − 0.5) × 40 = +10.
    assert data["driver_ev_delta"] == pytest.approx(10.0, abs=0.01)
    assert data["display_expected_price"] == pytest.approx(base_exp + 10.0, abs=0.01)
    # The per-scenario ladder is intentionally unmoved (portfolio-of-catalysts
    # effect, not a scenario re-run).
    assert data["per_scenario"]["base"]["display_price"] == pytest.approx(_PERSISTED["base"])


def test_blend_missing_symbol_404(client):
    resp = client.post("/engines/valuation/blend", json={"symbol": "NOPE"})
    assert resp.status_code == 404
