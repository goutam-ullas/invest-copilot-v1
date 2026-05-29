"""Phase A — narrative ↔ cash-flow contradiction detector + extended-forensic
surfacing in the quant briefing.

Pure-function + render tests (no DB, no LLM). Locks in:
  - _narrative_cashflow_tension fires only when a positive growth narrative
    co-occurs with a cash-flow/accrual red flag,
  - it stays silent when the narrative is flat OR the metrics are healthy OR
    data is missing (no false positives),
  - to_llm_context renders the previously-dropped extended forensic metrics and
    the NARRATIVE vs. CASH FLOW block.
"""
from __future__ import annotations

from app.engines.quant_briefing import (
    QuantBriefing,
    _narrative_cashflow_tension,
    _growth_narrative_is_positive,
)

_RAISED = {"guidance_direction": "raised"}
_FLAT = {"guidance_direction": "maintained"}
_REV_UP = {"revision_momentum_90d": "positive"}


def test_positive_narrative_detection():
    assert _growth_narrative_is_positive(_RAISED, None) is not None
    assert _growth_narrative_is_positive(None, _REV_UP) is not None
    assert _growth_narrative_is_positive(_FLAT, {"revision_momentum_90d": "flat"}) is None
    assert _growth_narrative_is_positive(None, None) is None


def test_tension_weak_cash_conversion():
    t = _narrative_cashflow_tension({"cash_conversion_ratio": 0.5}, _RAISED, None)
    assert any("CFO/NI" in s for s in t), t


def test_tension_receivables_outpace_revenue():
    t = _narrative_cashflow_tension({"receivables_vs_revenue_growth": 0.15}, None, _REV_UP)
    assert any("receivables" in s.lower() for s in t), t


def test_tension_inventory_building():
    t = _narrative_cashflow_tension({"inventory_trend": "building"}, _RAISED, None)
    assert any("inventory" in s.lower() for s in t), t


def test_no_tension_when_narrative_flat():
    # weak metrics but no positive narrative → gated off, no false positive
    t = _narrative_cashflow_tension(
        {"cash_conversion_ratio": 0.4, "inventory_trend": "building"}, _FLAT, None
    )
    assert t == []


def test_no_tension_when_metrics_healthy():
    t = _narrative_cashflow_tension(
        {"cash_conversion_ratio": 1.3, "receivables_vs_revenue_growth": -0.02,
         "inventory_trend": "stable", "earnings_sustainability": 0.85},
        _RAISED, None,
    )
    assert t == []


def test_missing_data_graceful():
    assert _narrative_cashflow_tension(None, None, None) == []
    assert _narrative_cashflow_tension({}, {}, {}) == []


def test_context_renders_extended_forensics_and_block():
    b = QuantBriefing(
        symbol="TEST",
        forensic={
            "piotroski_f": 6,
            "cash_conversion_ratio": 0.55,
            "receivables_vs_revenue_growth": 0.12,
            "inventory_trend": "building",
            "inventory_days": 73.0,
            "cash_conversion_cycle": 41.0,
            "earnings_sustainability": 0.45,
        },
        filing_sentiment=_RAISED,
    )
    ctx = b.to_llm_context()
    assert "Receivables vs revenue growth" in ctx
    assert "Inventory trend: building" in ctx
    assert "Cash conversion cycle" in ctx
    assert "Earnings sustainability" in ctx
    assert "### NARRATIVE vs. CASH FLOW" in ctx
    # tension lines present (raised guidance + multiple red flags)
    assert "⚠" in ctx


def test_context_block_says_no_divergence_when_clean():
    b = QuantBriefing(
        symbol="TEST",
        forensic={"cash_conversion_ratio": 1.4, "earnings_sustainability": 0.9},
        filing_sentiment=_RAISED,
    )
    ctx = b.to_llm_context()
    assert "### NARRATIVE vs. CASH FLOW" in ctx
    assert "No narrative/cash-flow divergence detected" in ctx
