"""One pipeline: inversion -> claims -> narration -> falsifiers.

The defect that motivated it: narration hung off `run_lead_analyst` and falsifier
triggers hung off `expectations_pipeline`, so a user-triggered analysis wrote
prose and ZERO triggers. Measured on AVGO with the flag ON.

The tests worth having are about what the pipeline REFUSES to do:
  - no LLM call when with_llm=False (the deterministic leg must be free)
  - no triggers when the flag is off
  - an abstaining symbol returns a complete result, not a failure
"""
from __future__ import annotations

import pytest

from app.engines.expectations import unified_pipeline as up


def test_frontier_scenarios_are_positions_not_prices():
    card = {
        "frontier": {"points": [
            {"terminal_margin": 0.3579, "margin_delta_pp": -5.0, "implied_5y_cagr": 0.3541},
            {"terminal_margin": 0.4079, "margin_delta_pp": 0.0, "implied_5y_cagr": 0.3297},
            {"terminal_margin": 0.5579, "margin_delta_pp": 15.0, "implied_5y_cagr": 0.2727},
        ]},
        "prior_point": {"implied_5y_cagr": 0.3297},
    }
    sc = up.frontier_scenarios(card)
    assert [s["kind"] for s in sc] == ["bear", "base", "bull"]

    bear = next(s for s in sc if s["kind"] == "bear")
    bull = next(s for s in sc if s["kind"] == "bull")
    base = next(s for s in sc if s["kind"] == "base")

    # bear = low margin, high growth. bull = high margin, low growth.
    assert bear["margin_delta_pp"] < bull["margin_delta_pp"]
    assert bear["required_5y_cagr"] > bull["required_5y_cagr"]
    # base is the prior point, not the midpoint of the range.
    assert base["required_5y_cagr"] == pytest.approx(0.3297)
    # NO scenario carries a price. That is the whole re-point.
    assert all(s["fair_value"] is None for s in sc)


def test_degenerate_frontier_yields_no_scenarios():
    assert up.frontier_scenarios({"frontier": {"points": []}}) == []
    assert up.frontier_scenarios({}) == []


def test_deterministic_leg_makes_no_llm_call(monkeypatch):
    """with_llm=False must not touch the claim typer or the narrator. If it ever
    does, an operator running the 'free' leg over a universe gets a surprise
    bill."""
    called = []
    import app.engines.expectations.claim_typer as ct
    import app.engines.expectations.expectations_narrator as nr
    monkeypatch.setattr(ct, "type_claims",
                        lambda *a, **k: called.append("claims") or {})
    monkeypatch.setattr(nr, "narrate",
                        lambda *a, **k: called.append("narrate") or {})

    monkeypatch.setattr(
        "app.engines.expectations.expectations_card.build_card",
        lambda s, region="us", conn=None: {
            "ok": True, "invertible": True, "card_id": "c1", "kernel_id": "k1",
            "prior_point": {"implied_5y_cagr": 0.30, "growth_durability_pct": 0.9},
            "frontier": {"points": [
                {"terminal_margin": 0.35, "margin_delta_pp": -5.0, "implied_5y_cagr": 0.35},
                {"terminal_margin": 0.50, "margin_delta_pp": 10.0, "implied_5y_cagr": 0.28},
            ]},
        })
    monkeypatch.setattr(up, "get_engine", lambda: _FakeEngine())
    monkeypatch.setattr(up, "_triggers_enabled", lambda: False)

    r = up.run_symbol_expectations("AAPL", with_llm=False)
    assert r["ok"] is True
    assert called == [], f"deterministic leg made LLM calls: {called}"
    assert r["triggers_written"] == 0
    assert len(r["scenarios"]) == 3


def test_abstention_is_a_complete_result_not_a_failure(monkeypatch):
    monkeypatch.setattr(
        "app.engines.expectations.expectations_card.build_card",
        lambda s, region="us", conn=None: {
            "ok": True, "invertible": False,
            "not_invertible_reason": "sector_not_fcf_invertible",
            "sector_methods": ["P/B vs ROE regression"],
        })
    monkeypatch.setattr(up, "get_engine", lambda: _FakeEngine())
    r = up.run_symbol_expectations("JPM", with_llm=True)
    assert r["ok"] is True, "an abstention must not read as a failed run"
    assert r["invertible"] is False
    assert r["reason"] == "sector_not_fcf_invertible"
    assert r["use_instead"]


class _FakeConn:
    def commit(self): pass
    def close(self): pass
    def execute(self, *a, **k): raise RuntimeError("no db in this test")


class _FakeEngine:
    def connect(self): return _FakeConn()


def test_positions_get_DISTINCT_falsifiers(monkeypatch):
    """The defect this guards: `_path_falsifier` takes a `kind` and never reads
    it, so calling it per scenario wrote the SAME threshold three times --
    three falsifiers by appearance, one number in fact. Measured on AVGO:
    bear/base/bull all 'revenue_growth_yoy below 36.90'.

    A position needing 35.4% growth must not share a falsifier with one needing
    27.3%.
    """
    inv = {
        "required_path": [
            {"revenue": 1.447e11, "revenue_growth": 0.447},
            {}, {}, {},
            {"revenue": 2.836e11},
        ],
        "cohort": {"sector": "Technology"},
    }
    monkeypatch.setattr(
        "app.engines.expectations.base_rate_engine.driver_at_percentile",
        lambda *a, **k: 0.342)

    thresholds = [
        up._position_falsifier(None, "AVGO", "us", inv, c)["threshold"]
        for c in (0.3541, 0.3297, 0.2727)
    ]
    assert len(set(thresholds)) == 3, f"positions share a falsifier: {thresholds}"
    # A position demanding MORE growth must be falsified by a HIGHER year-one
    # print, not a lower one.
    assert thresholds[0] > thresholds[1] > thresholds[2], thresholds


def test_position_falsifier_reports_no_headroom():
    """Headroom is measured against a path's year-one growth. A frontier point
    carries only a five-year CAGR, so publishing a headroom here would invent
    the number the reader would read as measured."""
    inv = {
        "required_path": [{"revenue": 1.447e11, "revenue_growth": 0.447}, {}, {}, {},
                          {"revenue": 2.836e11}],
        "cohort": {"sector": "Technology"},
    }
    import app.engines.expectations.base_rate_engine as bre
    orig = bre.driver_at_percentile
    bre.driver_at_percentile = lambda *a, **k: 0.342
    try:
        f = up._position_falsifier(None, "AVGO", "us", inv, 0.3297)
    finally:
        bre.driver_at_percentile = orig
    assert "headroom_pp" not in f
