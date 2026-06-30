from __future__ import annotations

import importlib

import app.engines.copilot_tools as ct


def _patch(monkeypatch):
    monkeypatch.setattr(ct, "_portfolio_summary", lambda p, user_id=None: {
        "type": "portfolio_summary",
        "concentration": {"hhi": 1850, "top_5_weight": 59.5, "max_single": {"symbol": "NVDA", "weight": 26.8}},
        "sector_weights": [{"sector": "Technology", "weight": 54.2}, {"sector": "Communication Services", "weight": 29.4}],
        "missing_sectors": ["Utilities", "Energy", "Real Estate"],
        "performance": {"sharpe_ratio": 0.07, "sortino_ratio": 0.1, "beta": 1.3, "total_return": 21.5, "max_drawdown": -18.0, "volatility": 0.28},
        "risk_analytics": {"portfolio_var_95": -0.12, "portfolio_cvar_95": -0.18, "diversification_ratio": 1.2, "max_correlated_pair": ["GOOG", "GOOGL"], "correlation_matrix": [[1]] * 50},
    })
    monkeypatch.setattr(ct, "_factor_attribution", lambda p, user_id=None: {
        "type": "factor_attribution", "ok": True,
        "tilts_json": {"growth": 1.4, "value": -0.6, "momentum": 0.9, "quality": 0.3},
        "market_factor_loading": 1.25, "nav_capm_beta": 1.28,
        "top_contributors_json": [{"symbol": "NVDA", "contribution": 0.56}] * 8,
    })
    monkeypatch.setattr(ct, "_stress_test", lambda p, user_id=None: {
        "type": "stress_test", "scenario": "All scenarios",
        "scenarios": [
            {"scenario": "Tech crash", "estimated_total_loss_pct": -25.8, "benchmark_impact_pct": -20.0,
             "worst_positions": [{"symbol": "AMD", "estimated_loss_pct": -62}, {"symbol": "NVDA", "estimated_loss_pct": -45}]},
            {"scenario": "Market crash", "estimated_total_loss_pct": -31.4, "benchmark_impact_pct": -28.0, "worst_positions": []},
        ],
    })
    monkeypatch.setattr("app.engines.portfolio_review.generate_portfolio_review", lambda uid: {
        "ok": True, "review": {
            "attention_items": [{"type": "concentration", "title": "NVDA 26.8%", "severity": "high"}] * 12,
            "actions": [{"type": "trim", "title": "Trim NVDA"}] * 7,
            "overall_status": "attention_needed",
        },
    })


def test_diagnose_portfolio_assembles_all_dimensions(monkeypatch):
    _patch(monkeypatch)
    out = ct._diagnose_portfolio({}, user_id="user-1")
    assert out["ok"] and out["type"] == "portfolio_diagnostic"
    # every requested dimension present
    assert out["concentration"]["max_single"]["symbol"] == "NVDA"
    assert "Utilities" in out["missing_sectors"]
    assert out["risk_adjusted_return"]["sharpe_ratio"] == 0.07
    assert out["factor_tilts"]["available"] is True
    assert out["factor_tilts"]["tilts"]["growth"] == 1.4
    # stress compacted + worst_case picked + correlation_matrix NOT dragged in
    assert out["stress"]["worst_case"]["scenario"] == "Market crash"
    assert len(out["stress"]["scenarios"]) == 2
    assert "correlation_matrix" not in out["risk_analytics"]
    # review caps applied
    assert len(out["attention_items"]) == 8
    assert len(out["actions"]) == 5
    assert out["overall_status"] == "attention_needed"


def test_stress_scenarios_dict_shape_is_normalized(monkeypatch):
    # Regression: stress_test('all') returns `scenarios` as a DICT keyed by name,
    # not a list. The diagnostic used to iterate the keys → 0 scenarios.
    _patch(monkeypatch)
    monkeypatch.setattr(ct, "_stress_test", lambda p, user_id=None: {
        "type": "stress_test", "scenario": "All scenarios",
        "scenarios": {  # DICT, the real prod shape
            "market_crash": {"scenario": "Market crash", "estimated_total_loss_pct": -31.4, "benchmark_impact_pct": -28.0, "worst_positions": []},
            "tech_crash": {"scenario": "Tech crash", "estimated_total_loss_pct": -25.8, "benchmark_impact_pct": -20.0, "worst_positions": []},
        },
    })
    out = ct._diagnose_portfolio({}, user_id="u1")
    assert len(out["stress"]["scenarios"]) == 2  # normalized from dict
    assert out["stress"]["worst_case"]["scenario"] == "Market crash"  # -31.4 is worst


def test_factor_dict_top_contributors_does_not_crash(monkeypatch):
    # Regression: top_contributors_json sometimes comes back as a DICT, not a
    # list — the [:5] slice used to crash → factor block dropped → model inferred.
    _patch(monkeypatch)
    monkeypatch.setattr(ct, "_factor_attribution", lambda p, user_id=None: {
        "ok": True, "tilts_json": {"quality": {"tilt": 0.66, "label": "significant_overweight"}},
        "market_factor_loading": 0.32, "nav_capm_beta": 1.4,
        "top_contributors_json": {"NVDA": 0.56},  # a DICT, not a list
    })
    out = ct._diagnose_portfolio({}, user_id="u1")
    assert out["factor_tilts"]["available"] is True  # did NOT crash → still available
    assert out["factor_tilts"]["tilts"]["quality"]["tilt"] == 0.66
    assert out["factor_tilts"]["top_contributors"] == []  # dict safely ignored


def test_factor_unavailable_is_marked_not_inferred(monkeypatch):
    # When factor_attribution can't compute, factor_tilts must be present with
    # available=False (so the LLM says "unavailable" rather than fabricating).
    _patch(monkeypatch)
    monkeypatch.setattr(ct, "_factor_attribution",
                        lambda p, user_id=None: {"type": "factor_attribution", "ok": False, "error": "Could not compute factor exposure"})
    out = ct._diagnose_portfolio({}, user_id="user-1")
    assert out["factor_tilts"]["available"] is False
    assert "reason" in out["factor_tilts"]
    assert "tilts" not in out["factor_tilts"]  # nothing to infer from
    # guidance instructs the model not to fabricate
    assert "do NOT infer" in out["guidance"]


def test_factor_ok_but_empty_tilts_marked_unavailable(monkeypatch):
    # ok:True but no tilts_json (e.g. no_positions message) → still unavailable.
    _patch(monkeypatch)
    monkeypatch.setattr(ct, "_factor_attribution",
                        lambda p, user_id=None: {"ok": True, "message": "no_positions"})
    out = ct._diagnose_portfolio({}, user_id="user-1")
    assert out["factor_tilts"]["available"] is False


def test_diagnose_portfolio_degrades_on_failure(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(ct, "_portfolio_summary", boom)
    monkeypatch.setattr(ct, "_factor_attribution", boom)
    monkeypatch.setattr(ct, "_stress_test", boom)
    monkeypatch.setattr("app.engines.portfolio_review.generate_portfolio_review", boom)
    out = ct._diagnose_portfolio({}, user_id="user-1")
    assert out["ok"] is True  # never raises; just sparse


def test_read_through_short_circuits_recompute(monkeypatch):
    # A fresh snapshot hit must return immediately WITHOUT recomputing the tools.
    called = {"summary": 0}

    def _summary(p, user_id=None):
        called["summary"] += 1
        return {}
    monkeypatch.setattr(ct, "_portfolio_summary", _summary)
    monkeypatch.setattr("app.engines.portfolio_snapshot.fetch_portfolio_snapshot",
                        lambda uid, account_id=None, region="us": {"type": "portfolio_diagnostic", "ok": True, "_from_snapshot": True, "concentration": {"cached": 1}})
    out = ct._diagnose_portfolio({}, user_id="u1")
    assert out["_from_snapshot"] is True
    assert out["concentration"]["cached"] == 1
    assert called["summary"] == 0  # recompute skipped


def test_miss_assembles_and_persists(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setattr("app.engines.portfolio_snapshot.fetch_portfolio_snapshot",
                        lambda uid, account_id=None, region="us": None)
    persisted = {}
    monkeypatch.setattr("app.engines.portfolio_snapshot.persist_portfolio_snapshot",
                        lambda uid, payload, account_id=None, region="us": persisted.update(payload) or True)
    out = ct._diagnose_portfolio({}, user_id="u1")
    assert out["concentration"]["max_single"]["symbol"] == "NVDA"
    assert persisted.get("type") == "portfolio_diagnostic"  # assembled blob was persisted


def test_registration_gated(monkeypatch):
    monkeypatch.setenv("DIAGNOSE_PORTFOLIO_ENABLED", "1")
    importlib.reload(ct)
    assert "diagnose_portfolio" in {t["name"] for t in ct.TOOLS}
    assert "diagnose_portfolio" in {d["name"] for d in ct.get_anthropic_tool_definitions()}
    monkeypatch.delenv("DIAGNOSE_PORTFOLIO_ENABLED", raising=False)
    importlib.reload(ct)
