from __future__ import annotations

from app.engines.copilot_tools import _verification_block


def test_none_on_legacy_row():
    # No adversarial/bull keys → None (legacy rows degrade gracefully)
    assert _verification_block({}, "POSITIVE", 70, include_items=False) is None
    assert _verification_block({"per_scenario_blended_prices": {}}, "POSITIVE", 70, include_items=False) is None


def test_packs_bear_and_bull_with_severity_sort():
    cl = {
        "adversarial_challenge": {
            "strongest_bear_case": "TAM saturates by FY27",
            "thesis_challenge": "Growth decelerates faster than consensus.",
            "rebuttals": [
                {"assumption_targeted": "20% rev growth", "rebuttal": "comps tougher", "severity": "low"},
                {"assumption_targeted": "margin expansion", "rebuttal": "pricing pressure", "severity": "high"},
                {"assumption_targeted": "share gains", "rebuttal": "new entrant", "severity": "medium"},
                {"assumption_targeted": "x", "rebuttal": "y", "severity": "high"},
            ],
            "items": [{"title": "10-K risk", "source_url": "http://edgar"}],
        },
        "bull_champion": {
            "strongest_bull_case": "AI cycle extends 3 more years",
            "thesis_reinforcement": "Datacenter demand structurally higher.",
            "reinforcements": [
                {"assumption_targeted": "margin", "reinforcement": "mix shift up", "severity": "high"},
            ],
            "items": [{"title": "Item 7 tailwind", "source_url": "http://edgar2"}],
        },
    }
    v = _verification_block(cl, "POSITIVE", 78, include_items=True)
    assert v["challenged"] is True
    assert v["view"] == "POSITIVE"
    assert v["conviction_landed"] == 78
    # high-severity rebuttals float to the top; capped at 3
    sev = [r["severity"] for r in v["bear"]["rebuttals"]]
    assert sev[0] == "high"
    assert len(v["bear"]["rebuttals"]) == 3
    assert v["bear"]["strongest_bear_case"].startswith("TAM")
    assert v["bull"]["strongest_bull_case"].startswith("AI cycle")
    # items present only because include_items=True
    assert v["bear_items"] and v["bull_items"]


def test_items_excluded_in_summary_depth():
    cl = {"adversarial_challenge": {"strongest_bear_case": "x", "rebuttals": [], "items": [{"title": "t"}]}}
    v = _verification_block(cl, "NEUTRAL", 50, include_items=False)
    assert "bear_items" not in v
    assert v["bull"] is None  # only bear present


def test_bear_only_and_bull_only():
    bear_only = _verification_block({"adversarial_challenge": {"strongest_bear_case": "b"}}, "NEGATIVE", 40, include_items=False)
    assert bear_only["bear"] is not None and bear_only["bull"] is None
    bull_only = _verification_block({"bull_champion": {"strongest_bull_case": "u"}}, "POSITIVE", 80, include_items=False)
    assert bull_only["bull"] is not None and bull_only["bear"] is None
