"""Tests for base_cases support parity (UI refinement Issue 2).

The base scenario card historically showed no "Supporting" block because
there was no `base_cases` concept in the LLM output. These tests lock in:
  1. finalize_report exposes `base_cases` in its tool input_schema.
  2. The API research-shaper normalizes + emits `base_cases` under
     `narrative.base_cases` so the frontend can route it to the base card.

Both are deterministic (no LLM, no DB) — they assert the wiring contract.
"""
from __future__ import annotations


def test_finalize_report_schema_exposes_base_cases():
    from app.engines.analyst_tools import get_analyst_tool_definitions

    tools = get_analyst_tool_definitions()
    finalize = next((t for t in tools if t.get("name") == "finalize_report"), None)
    assert finalize is not None, "finalize_report tool not registered"
    props = finalize["input_schema"]["properties"]
    assert "base_cases" in props, "finalize_report must accept base_cases"
    # Same array-of-object shape as bull_cases/bear_cases
    assert props["base_cases"]["type"] == "array"
    item_props = props["base_cases"]["items"]["properties"]
    assert "title" in item_props and "body" in item_props


def test_finalize_report_base_cases_optional_not_required():
    """base_cases must NOT be in the required list — adding a hard gate
    would force extra reconciliation retries (cost) on mature mega-caps."""
    from app.engines.analyst_tools import get_analyst_tool_definitions

    tools = get_analyst_tool_definitions()
    finalize = next(t for t in tools if t.get("name") == "finalize_report")
    required = finalize["input_schema"].get("required") or []
    assert "base_cases" not in required


def test_shaper_emits_base_cases_in_narrative(monkeypatch):
    """_shape_research_dual_channel should pass checklist.base_cases through
    to narrative.base_cases (normalized to {title, body} dicts)."""
    from app.routes import engines as eng

    checklist = {
        "view": "NEUTRAL",
        "conviction": 60,
        "bull_cases": [{"title": "Upside", "body": "AI supercycle."}],
        "bear_cases": [{"title": "Risk", "body": "Tariffs."}],
        "base_cases": [
            {"title": "Installed base", "body": "2.2B active devices drive recurring Services revenue."},
            {"title": "Margin structure", "body": "Services mix lifts blended gross margin."},
        ],
    }
    row = {
        "symbol": "AAPL",
        "region": "us",
        "view": "NEUTRAL",
        "conviction": 60,
        "checklist_json": checklist,
        "thesis": "Test thesis.",
        "price_snapshot": {"price": 200.0},
        "target_range": {"target_base": 195.0},
    }
    shaped = eng._shape_research_dual_channel(row)
    narrative = shaped.get("narrative") or {}
    base = narrative.get("base_cases") or []
    assert len(base) == 2, f"expected 2 base_cases, got {base!r}"
    titles = {(c.get("title") or "") for c in base}
    assert "Installed base" in titles
    assert "Margin structure" in titles
