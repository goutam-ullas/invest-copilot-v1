from __future__ import annotations

"""Phase 2 — evidence-independence reconciler gate + scorecard dimension."""

from app.engines.analyst_tools import (
    _reconcile_scenario_pipeline_checks,
    _handle_submit_valuation_scorecard,
)

_INDEP_ERR = "grounded in at least one INDEPENDENT"


def _ro():
    return {
        "modeling_frame": {
            "business_model": "x",
            "key_opportunities_to_model": [{"name": "a"}, {"name": "b"}],
        },
        "scenario_bear": {"catalyst": "Demand compression scenario"},
        "scenario_base": {"catalyst": "Steady demand scenario"},
        "scenario_bull": {"catalyst": "Reacceleration scenario"},
        "_stress_called": True,
        "_bull_champion_called": True,
        "_adversarial_called": True,
    }


def test_variant_without_independent_signal_rejected():
    params = {
        "variant_perception": (
            "Management's guidance and the MD&A suggest the demand compression "
            "scenario is overstated while the reacceleration scenario is underbaked."
        ),
        "caveats": [{"severity": "LOW", "description": "x"}, {"severity": "LOW", "description": "y"}],
    }
    errors = _reconcile_scenario_pipeline_checks(params, _ro())
    assert any(_INDEP_ERR in e for e in errors)


def test_variant_with_independent_signal_passes_gate():
    params = {
        "variant_perception": (
            "Sell-side consensus and bearish options flow underweight the "
            "reacceleration scenario; short interest is elevated vs the demand "
            "compression scenario the Street is pricing."
        ),
        "caveats": [{"severity": "LOW", "description": "x"}, {"severity": "LOW", "description": "y"}],
    }
    errors = _reconcile_scenario_pipeline_checks(params, _ro())
    assert not any(_INDEP_ERR in e for e in errors)


def test_gate_can_be_disabled(monkeypatch):
    import app.engines.analyst_tools as at
    monkeypatch.setattr(at, "_RECONCILE_VARIANT_INDEPENDENCE", False)
    params = {
        "variant_perception": "Pure management guidance read, no independent source.",
        "caveats": [{"severity": "LOW", "description": "x"}, {"severity": "LOW", "description": "y"}],
    }
    errors = at._reconcile_scenario_pipeline_checks(params, _ro())
    assert not any(_INDEP_ERR in e for e in errors)


# ── Scorecard evidence_independence dimension ───────────────────────────────

def test_scorecard_captures_independence_and_caps_conviction():
    res = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE", "quality": "POSITIVE", "momentum": "POSITIVE",
        "consensus": "POSITIVE", "risk": "NEUTRAL", "optionality": "POSITIVE",
        "evidence_independence": "NEGATIVE",
    })
    assert res["scorecard"]["evidence_independence"] == "NEGATIVE"
    # 5 POSITIVE → suggested view still POSITIVE (independence is NOT a vote)
    assert res["suggested_view"] == "POSITIVE"
    # conviction guidance carries the cap
    assert "CAP conviction" in res["conviction_guidance"]


def test_scorecard_independence_not_a_vote():
    # NEGATIVE independence must not flip the 6-dim vote tally
    res_neg = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE", "quality": "POSITIVE", "momentum": "POSITIVE",
        "consensus": "POSITIVE", "risk": "POSITIVE", "optionality": "NEUTRAL",
        "evidence_independence": "NEGATIVE",
    })
    assert "5 POSITIVE" in res_neg["vote_summary"]
    assert res_neg["suggested_view"] == "POSITIVE"


def test_scorecard_independence_defaults_neutral():
    res = _handle_submit_valuation_scorecard({
        "valuation": "NEUTRAL", "quality": "NEUTRAL", "momentum": "NEUTRAL",
        "consensus": "NEUTRAL", "risk": "NEUTRAL", "optionality": "NEUTRAL",
    })
    assert res["scorecard"]["evidence_independence"] == "NEUTRAL"
    assert "CAP conviction" not in res["conviction_guidance"]
