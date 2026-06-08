"""Opportunity-card fields never blank: deterministic fallbacks for
why_now / primary_risk / falsifier when the Lead Analyst left them empty,
with Risk (primary_risk) and Test (falsifier) drawing from different sources
so they never duplicate.
"""
from app.engines.analyst import _build_idea_payload, _first_text


def test_first_text_strings_and_dicts():
    assert _first_text(["", "  ", "real"]) == "real"
    assert _first_text([{"title": "T1"}], "title") == "T1"
    assert _first_text([{"trigger": "watch X"}], "trigger") == "watch X"
    assert _first_text("  hi ") == "hi"
    assert _first_text(None) is None
    assert _first_text([]) is None


def test_blank_slots_filled_and_risk_differs_from_test():
    row = {
        "symbol": "TST", "view": "POSITIVE", "conviction": 70,
        "thesis": "Durable compounder at a fair price.",
        "explanation_short": "Margin inflection plus a buyback just authorized.",
        "risks": "Margin compression if input costs rise. Customer concentration in top-3.",
        "checklist_json": {
            "bear_cases": ["Demand softens in H2"],
            "monitoring_triggers": ["Gross margin below 38% for two straight quarters"],
            # why_now / primary_risk / falsifier intentionally ABSENT (the bug)
        },
    }
    idea = _build_idea_payload(row)
    assert idea["why_now"], "why_now should fall back to explanation_short"
    assert idea["primary_risk"], "primary_risk should fall back to a risk bullet"
    assert idea["falsifier"], "falsifier (Test) should fall back to a monitoring trigger"
    # The two slots must not show identical text.
    assert idea["primary_risk"] != idea["falsifier"]
    # Test pulled from the monitoring trigger (distinct source), not the risk text.
    assert "Gross margin" in idea["falsifier"]


def test_bear_scenario_fallback_when_no_risk_content():
    # canonical_template-style row: empty risks, no bear_cases/monitoring. The
    # "Watch out for" tile must still render via the bear-scenario downside.
    row = {
        "symbol": "TST", "view": "POSITIVE", "conviction": 60,
        "thesis": "Quality compounder.", "risks": "",
        "target_range": {"target_low": 80, "target_base": 120, "target_high": 150},
        "checklist_json": {},
    }
    idea = _build_idea_payload(row)
    assert idea["primary_risk"], "primary_risk should fall back to the bear scenario"
    assert "Bear case" in idea["primary_risk"] and "80" in idea["primary_risk"]


def test_explicit_values_are_not_overwritten():
    row = {
        "symbol": "TST", "view": "POSITIVE", "conviction": 70,
        "thesis": "x", "risks": "some risk",
        "checklist_json": {
            "why_now": "Real why-now from the analyst.",
            "primary_risk": "Real primary risk.",
            "falsifier": "Real falsifier.",
            "monitoring_triggers": ["a trigger"],
        },
    }
    idea = _build_idea_payload(row)
    assert idea["why_now"] == "Real why-now from the analyst."
    assert idea["primary_risk"] == "Real primary risk."
    assert idea["falsifier"] == "Real falsifier."
