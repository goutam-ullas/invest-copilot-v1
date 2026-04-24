"""Phase 7.41 — unit tests for portfolio_research_signals helper.

Pure-function tests for the scenario-weighted return derivation and
the stress-amplifier. The DB-bound fetch_research_signals path is
smoke-tested with an integration fixture.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from app.engines.portfolio_research_signals import (
    ResearchSignal,
    _compute_scenario_expected_return,
    fetch_research_signals,
    research_stress_amplifier,
)


# ── Pure scenario math ──────────────────────────────────────────────────────


@pytest.mark.unit
def test_scenario_expected_return_legacy_nested_dict_shape():
    # Legacy storage: scenarios.{bear,base,bull}.price (nested dicts).
    scenarios = {
        "bear": {"price": 70.0},
        "base": {"price": 100.0},
        "bull": {"price": 150.0},
    }
    probs = {"bear": 0.25, "base": 0.50, "bull": 0.25}
    annual, bear_r, base_r, bull_r = _compute_scenario_expected_return(
        scenarios, None, probs, current_price=100.0, horizon_months=12.0,
    )
    assert bear_r == pytest.approx(-0.30)
    assert base_r == pytest.approx(0.00)
    assert bull_r == pytest.approx(0.50)
    # Weighted return = -0.075 + 0 + 0.125 = +0.05
    assert annual is not None
    assert annual == pytest.approx(0.05, abs=0.01)


@pytest.mark.unit
def test_scenario_expected_return_phase_7_5_blended_prices_shape():
    # Phase 7.5+ storage: per_scenario_blended_prices.{bear,base,bull} floats.
    # This is the shape the production DB actually has for NVDA.
    blended = {"bear": 70.0, "base": 100.0, "bull": 150.0}
    probs = {"bear": 0.25, "base": 0.50, "bull": 0.25}
    annual, bear_r, base_r, bull_r = _compute_scenario_expected_return(
        None, blended, probs, current_price=100.0,
    )
    assert bear_r == pytest.approx(-0.30)
    assert bull_r == pytest.approx(0.50)
    assert annual == pytest.approx(0.05, abs=0.01)


@pytest.mark.unit
def test_scenario_expected_return_renormalizes_bad_probs():
    # Probs sum to 0.8 (data quality issue) — should renormalize.
    blended = {"bear": 80.0, "base": 100.0, "bull": 120.0}
    probs = {"bear": 0.20, "base": 0.40, "bull": 0.20}  # sums to 0.80
    annual, _, _, _ = _compute_scenario_expected_return(None, blended, probs, 100.0)
    # After renorm: 0.25 / 0.50 / 0.25 → weighted = -0.05 + 0 + 0.05 = 0
    assert annual == pytest.approx(0.00, abs=0.01)


@pytest.mark.unit
def test_scenario_expected_return_missing_current_price():
    annual, _, _, _ = _compute_scenario_expected_return(
        None, {"base": 100}, None, current_price=None,
    )
    assert annual is None


@pytest.mark.unit
def test_scenario_expected_return_caps_extreme_rally():
    # 10× scenario on bear-weighted portfolio shouldn't produce 900%+
    # annualized drift that blows up Monte Carlo.
    blended = {"bear": 95.0, "base": 100.0, "bull": 1000.0}  # 10× — stale data
    probs = {"bear": 0.10, "base": 0.10, "bull": 0.80}
    annual, _, _, _ = _compute_scenario_expected_return(None, blended, probs, 100.0)
    assert annual is not None
    assert annual <= 2.0  # capped at +200%/year


# ── Stress-amplifier ────────────────────────────────────────────────────────


@pytest.mark.unit
def test_stress_amplifier_no_research_returns_one():
    sig = ResearchSignal(symbol="X", has_research=False)
    assert research_stress_amplifier(sig) == 1.0


@pytest.mark.unit
def test_stress_amplifier_scales_with_high_caveats():
    sig = ResearchSignal(symbol="X", has_research=True, caveat_high_count=2)
    amp = research_stress_amplifier(sig)
    # 1.0 + 0.15 * 2 = 1.30
    assert amp == pytest.approx(1.30, abs=0.01)


@pytest.mark.unit
def test_stress_amplifier_caps_at_1_6():
    # 3 HIGH + 3 MEDIUM + low conviction + wide bear:
    # 1.0 + 0.45 + 0.15 + 0.10 + 0.10 = 1.80 → capped 1.6
    sig = ResearchSignal(
        symbol="X",
        has_research=True,
        caveat_high_count=3,
        caveat_medium_count=3,
        conviction=40,
        bear_return=-0.40,
    )
    assert research_stress_amplifier(sig) == 1.6


@pytest.mark.unit
def test_stress_amplifier_low_conviction_adds_bump():
    low = ResearchSignal(symbol="X", has_research=True, conviction=40)
    high = ResearchSignal(symbol="X", has_research=True, conviction=80)
    assert research_stress_amplifier(low) > research_stress_amplifier(high)


# ── DB round-trip ──────────────────────────────────────────────────────────


def _insert_research(db_engine, symbol: str, view: str, conviction: int, ck: dict) -> None:
    with db_engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO analyst_research
                    (symbol, region, view, conviction, target_range,
                     price_snapshot, checklist_json)
                VALUES (:s, 'us', :v, :c, :tr, :ps, :ck)
                """
            ),
            {
                "s": symbol,
                "v": view,
                "c": conviction,
                "tr": json.dumps({"expected": 182.0, "target_base": 178.0}),
                "ps": json.dumps({"price": 163.0}),
                "ck": json.dumps(ck),
            },
        )


@pytest.mark.integration
def test_fetch_research_signals_full_payload(db_engine):
    # Phase 7.5+ storage shape: per_scenario_blended_prices flat floats +
    # per_scenario_assumptions with forward_pe + scenario_probabilities.
    # This matches the production DB layout verified via ssh smoke.
    ck = {
        "per_scenario_blended_prices": {
            "bear": 142.0,
            "base": 178.0,
            "bull": 240.0,
        },
        "scenario_probabilities": {"bear": 0.25, "base": 0.55, "bull": 0.20},
        "per_scenario_assumptions": {
            "bear": {"catalyst": "Hyperscaler capex slowdown"},
            "base": {
                "catalyst": "Blackwell cycle sustains",
                "forward_pe": {"multiple": 32.0},
            },
            "bull": {"catalyst": "Sovereign AI accelerates"},
        },
        "caveats": [
            {"severity": "HIGH", "description": "Customer concentration"},
            {"severity": "MEDIUM", "description": "Export controls"},
        ],
        "sector": "Technology",
    }
    _insert_research(db_engine, "NVDA", "POSITIVE", 78, ck)

    signals = fetch_research_signals(["NVDA", "DOESNOTEXIST"])
    nvda = signals["NVDA"]
    assert nvda.has_research is True
    assert nvda.view == "POSITIVE"
    assert nvda.conviction == 78
    # Scenario returns computed against current_price=163
    assert nvda.bear_return == pytest.approx(-0.129, abs=0.01)
    assert nvda.base_return == pytest.approx(0.092, abs=0.01)
    assert nvda.bull_return == pytest.approx(0.472, abs=0.01)
    # Weighted expected (annualized to 12mo, scenarios already 12mo): positive
    assert nvda.scenario_expected_return_annual is not None
    assert 0.05 < nvda.scenario_expected_return_annual < 0.30
    # Catalysts
    assert nvda.bear_catalyst == "Hyperscaler capex slowdown"
    assert "Blackwell" in (nvda.base_catalyst or "")
    # Forward PE + implied agent EPS
    assert nvda.agent_base_forward_pe == 32.0
    assert nvda.agent_base_eps is not None
    assert nvda.agent_base_eps == pytest.approx(178.0 / 32.0, abs=0.1)
    # Caveats
    assert nvda.caveat_high_count == 1
    assert nvda.caveat_medium_count == 1
    # Missing symbol present but has_research=False
    assert signals["DOESNOTEXIST"].has_research is False


@pytest.mark.integration
def test_fetch_research_signals_handles_missing_probs(db_engine):
    # No scenario_probabilities — should default to 25/50/25. Exercises
    # the legacy scenarios.{name}.price nested-dict shape too.
    ck = {
        "scenarios": {
            "bear": {"price": 80},
            "base": {"price": 100},
            "bull": {"price": 120},
        },
    }
    _insert_research(db_engine, "XYZ", "NEUTRAL", 55, ck)
    signals = fetch_research_signals(["XYZ"])
    xyz = signals["XYZ"]
    assert xyz.has_research is True
    # Default 25/50/25 on -20/0/+20 scenarios → weighted 0
    assert xyz.scenario_expected_return_annual == pytest.approx(0.0, abs=0.01)


@pytest.mark.integration
def test_fetch_research_signals_empty_symbol_list(db_engine):
    assert fetch_research_signals([]) == {}
    assert fetch_research_signals(["", "  ", None]) == {}  # type: ignore[list-item]
