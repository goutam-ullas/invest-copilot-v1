"""The Lead Analyst's `finalize_report` now carries a genuine `falsifier`
(the Opportunities card's "Test" slot). When the agent authors one it passes
through verbatim; when it omits one, `_handle_finalize_report` synthesizes a
thesis-breaker from the strongest bear case / first risk — kept distinct from
`primary_risk` so the card's Risk and Test slots never duplicate.
"""
from __future__ import annotations

from app.engines.analyst_tools import _synthesize_falsifier, _handle_finalize_report


# ── helper: _synthesize_falsifier ──────────────────────────────────────────


def test_synth_prefers_bear_case():
    params = {
        "primary_risk": "Customer concentration in top-3 accounts.",
        "bear_cases": [{"title": "Demand softens", "body": "Datacenter orders fall 20% as hyperscalers digest capacity."}],
        "risks": ["Margin compression if input costs rise."],
    }
    out = _synthesize_falsifier(params)
    assert "Datacenter orders" in out


def test_synth_skips_candidate_equal_to_primary_risk():
    pr = "Margin compression if input costs rise."
    params = {
        "primary_risk": pr,
        "bear_cases": [{"body": pr}],            # same text as primary_risk
        "risks": ["Demand softens in H2."],      # distinct → should win
    }
    out = _synthesize_falsifier(params)
    assert out == "Demand softens in H2."
    assert out != pr


def test_synth_returns_none_when_nothing_to_use():
    assert _synthesize_falsifier({"primary_risk": "x"}) is None


def test_synth_returns_none_when_only_candidate_equals_primary_risk():
    # The lone candidate is identical to primary_risk → None, so "Test" never
    # duplicates "Risk" (the read-path fallback then sources Test from elsewhere).
    params = {"primary_risk": "Demand softens.", "bear_cases": ["Demand softens."]}
    assert _synthesize_falsifier(params) is None


def test_synth_handles_string_bear_cases():
    params = {"bear_cases": ["Backlog conversion stalls below 70%."]}
    assert _synthesize_falsifier(params) == "Backlog conversion stalls below 70%."


# ── handler: _handle_finalize_report (legacy / reconcile-off path) ──────────
# LA_RECONCILE_VERDICT defaults off in tests, so finalize returns params
# verbatim as the verdict. We only assert the falsifier wiring here. The
# narrative_sensitivity_drivers gate runs first, so supply a valid set.

_VALID_QN = (
    "FCF compressed from $73B to $7.7B over three years as capex doubled to "
    "$80B. AWS operating margin expanded from 27% to 35% over the same window. "
    "Buybacks halted in FY25 versus $6B in prior years; cash redirected to "
    "capex. North America segment margin recovered to 6.5% from a -0.9% trough "
    "in FY22. Guidance was met or beat in 8 of 8 quarters."
)

_VALID_DRIVERS = [
    {"name": "Datacenter rev growth FY27", "mechanism": "Higher datacenter revenue lifts the base case target materially.", "magnitude_dollar": 12.0, "direction": "up", "source": "opportunity"},
    {"name": "Gross margin expansion", "mechanism": "Each point of gross margin flows to operating income and the multiple.", "magnitude_dollar": 6.0, "direction": "up", "source": "opportunity"},
    {"name": "AI capex deceleration risk", "mechanism": "Slower hyperscaler capex compresses order volume and revenue.", "magnitude_dollar": -9.0, "direction": "down", "source": "risk_factor"},
    {"name": "Pricing pressure from peers", "mechanism": "Competitive ASP discounts erode gross margin and the base target.", "magnitude_dollar": -5.0, "direction": "down", "source": "risk_factor"},
]


def _finalize(params):
    res = _handle_finalize_report(params, current_price=100.0)
    assert res.get("finalized") is True, res
    return res["verdict"]


def test_authored_falsifier_passes_through():
    v = _finalize({
        "conviction_score": 60, "target_base": 110, "thesis": "t",
        "methodology_used": ["dcf"], "explanation_short": "e",
        "variant_perception": "vp", "quality_narrative": _VALID_QN,
        "narrative_sensitivity_drivers": _VALID_DRIVERS,
        "falsifier": "Gross margin below 38% for two consecutive quarters.",
        "bear_cases": [{"body": "something else"}],
    })
    assert v["falsifier"] == "Gross margin below 38% for two consecutive quarters."


def test_omitted_falsifier_is_synthesized_from_bear_case():
    v = _finalize({
        "conviction_score": 60, "target_base": 110, "thesis": "t",
        "methodology_used": ["dcf"], "explanation_short": "e",
        "variant_perception": "vp", "quality_narrative": _VALID_QN,
        "narrative_sensitivity_drivers": _VALID_DRIVERS,
        "primary_risk": "Customer concentration in top-3 accounts.",
        "bear_cases": [{"body": "Datacenter orders fall 20% as hyperscalers digest capacity."}],
        # falsifier intentionally absent
    })
    assert v.get("falsifier")
    assert "Datacenter orders" in v["falsifier"]
    assert v["falsifier"] != v.get("primary_risk")
