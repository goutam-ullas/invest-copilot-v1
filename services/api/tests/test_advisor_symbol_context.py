"""Phase 7.40 — build_symbol_context_block unit tests.

The builder is the critical piece of the stock-context wire-up: when
a user asks *any* stock question, the advisor's system prompt gains a
per-symbol research digest. These tests verify:
  • every Phase 7.5+ field that should appear does appear
  • missing fields degrade to nothing (no "N/A" litter)
  • Pro gating hides forensic scores for Starter users
  • the drift-rebased marker shows up when set
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from app.engines.advisor import build_symbol_context_block


def _insert_research_row(db_engine, symbol: str, checklist: dict, **row_overrides) -> None:
    """Insert a canned analyst_research row so the builder can read it.

    Real schema uses `view` + `thesis` (not analyst_view + explanation_short).
    """
    row = {
        "symbol": symbol,
        "region": "us",
        "view": "POSITIVE",
        "conviction": 78,
        "upside_pct": 0.12,
        "target_range": json.dumps({"expected": 182.0, "target_base": 178.0}),
        "price_snapshot": json.dumps({"price": 163.0}),
        "checklist_json": json.dumps(checklist),
        "thesis": "Sample thesis summary used when narrative.thesis absent.",
    }
    row.update(row_overrides)
    with db_engine.begin() as conn:
        cols = list(row.keys())
        placeholders = ", ".join(f":{c}" for c in cols)
        conn.execute(
            text(f"INSERT INTO analyst_research ({', '.join(cols)}) VALUES ({placeholders})"),
            row,
        )


@pytest.mark.integration
def test_block_contains_all_phase_7_5_fields(db_engine):
    ck = {
        "triad_source": "blended_multi_method",
        "variant_perception": "Consensus underweights enterprise AI-workload attach rate.",
        "primary_risk": "Margin compression if hyperscaler capex decelerates.",
        "scenarios": {
            "bear": {"price": 142.0},
            "base": {"price": 178.0},
            "bull": {"price": 240.0},
        },
        "scenario_probabilities": {"bear": 0.25, "base": 0.55, "bull": 0.20},
        "per_scenario_assumptions": {
            "base": {"catalyst": "Data-center revenue holds +40% YoY"},
            "bull": {"catalyst": "Sovereign AI deployments accelerate"},
            "bear": {"catalyst": "CSP capex slowdown hits margins"},
        },
        "bull_champion": {
            "items": [
                {
                    "title": "AI leadership",
                    "body": "Dominant GPU share in training + inference; hyperscaler lock-in via CUDA.",
                    "source_line": "10-K Item 7 · Accession 0001045810-25-000001",
                },
                {
                    "title": "Data-center TAM",
                    "body": "Server-attach growth 40% YoY; sovereign-AI pipeline adds $30B.",
                    "source_line": "Q3 2025 earnings call",
                },
            ]
        },
        "adversarial_challenge": {
            "items": [
                {
                    "title": "Valuation stretch",
                    "body": "Trading at 55x fwd earnings; any AI-capex air-pocket repricers fast.",
                    "source_line": "10-K Item 1A risk factor",
                },
            ]
        },
        "caveats": [
            {"description": "Export-control exposure not priced into DCF", "severity": "MEDIUM"},
            {"description": "Customer concentration: top-4 hyperscalers = 50% of revenue", "severity": "HIGH"},
        ],
        "sell_side_meta": {
            "analyst_count": 17,
            "buy_count": 12,
            "hold_count": 3,
            "sell_count": 2,
            "fetched_at": "2026-04-15T00:00:00Z",
        },
        "sell_side_pt": 180.0,
        "transcript_meta": {
            "quarter_label": "Q3 2025",
            "call_date": "2025-11-07",
            "guidance_direction": "raised",
        },
        "forensic_scores": {
            "piotroski": 8,
            "beneish": "pass",
            "altman_z": 9.2,
        },
        "narrative": {"thesis": "Narrative thesis field from Phase 7.23 composer."},
    }
    _insert_research_row(db_engine, "NVDA", ck)

    block = build_symbol_context_block("NVDA", is_pro=True)
    assert block is not None

    # Header
    assert "SYMBOL CONTEXT — NVDA" in block
    assert "conviction 78" in block
    # View + expected
    assert "POSITIVE" in block
    assert "$182" in block
    assert "$163" in block
    # Methodology label
    assert "blended_multi_method" in block
    # Scenarios with probabilities + catalysts
    assert "Bear" in block and "Base" in block and "Bull" in block
    assert "$142" in block and "$178" in block and "$240" in block
    assert "p=25%" in block and "p=55%" in block and "p=20%" in block
    assert "Data-center revenue holds" in block
    # View holds / would shift
    assert "View holds while:" in block
    assert "Would shift more constructive if:" in block
    assert "Sovereign AI deployments accelerate" in block
    assert "Would shift cautious if:" in block
    assert "Margin compression" in block
    # Variant perception
    assert "Consensus underweights enterprise AI-workload attach rate" in block
    # Filing-backed bullets
    assert "Bull bullets (filing-backed):" in block
    assert "AI leadership" in block
    assert "Accession 0001045810-25-000001" in block
    assert "Bear bullets (filing-backed):" in block
    assert "Valuation stretch" in block
    # Caveats
    assert "Caveats not priced into DCF:" in block
    assert "Export-control exposure" in block
    assert "[HIGH]" in block  # severity prefix
    # Sell-side consensus
    assert "17 analysts" in block
    assert "buy/hold/sell 12/3/2" in block
    # Transcript
    assert "Q3 2025" in block
    assert "raised" in block
    # Forensic (Pro sees it)
    assert "Piotroski 8" in block
    assert "Beneish pass" in block
    assert "Altman Z 9.2" in block
    # Thesis summary
    assert "Narrative thesis field from Phase 7.23 composer" in block


@pytest.mark.integration
def test_missing_fields_degrade_silently(db_engine):
    # Minimal row — just a view, no scenarios / caveats / forensic.
    _insert_research_row(db_engine, "XYZ", {
        "variant_perception": "Only variant perception is set.",
    })

    block = build_symbol_context_block("XYZ", is_pro=True)
    assert block is not None

    # Header + view line always present.
    assert "SYMBOL CONTEXT — XYZ" in block
    assert "POSITIVE" in block
    # No leaks from omitted fields.
    assert "Scenarios (probability-weighted):" not in block
    assert "Bull bullets (filing-backed):" not in block
    assert "Bear bullets (filing-backed):" not in block
    assert "Caveats not priced into DCF:" not in block
    assert "Forensic" not in block
    assert "Sell-side consensus:" not in block
    assert "Latest earnings signal:" not in block


@pytest.mark.integration
def test_starter_plan_hides_forensic_details(db_engine):
    _insert_research_row(db_engine, "ABC", {
        "forensic_scores": {"piotroski": 8, "beneish": "pass", "altman_z": 9.2},
    })
    block = build_symbol_context_block("ABC", is_pro=False)
    assert block is not None
    # Starter sees the gate hint, not the numbers.
    assert "available on Pro" in block
    assert "Piotroski 8" not in block
    assert "Beneish pass" not in block


@pytest.mark.integration
def test_drift_rebased_marker(db_engine):
    _insert_research_row(db_engine, "BKNG", {
        "_rebased": True,
        "variant_perception": "rebased story",
    })
    block = build_symbol_context_block("BKNG")
    assert block is not None
    assert "rebased to live price" in block


@pytest.mark.integration
def test_returns_none_when_no_research(db_engine):
    assert build_symbol_context_block("DOESNOTEXIST") is None
    assert build_symbol_context_block("") is None
    assert build_symbol_context_block("   ") is None


@pytest.mark.integration
def test_shipdark_denylist_excludes_engine_but_serves_la_etf_demo(db_engine):
    """Ship-dark guard (Phase-3 B2): the reader is a DENYLIST — it must exclude
    ONLY expectations_engine:v1 compat rows (the ship-dark leak) while still
    serving lead_analyst:v1, etf_verdict_* and demo/NULL rows. An allowlist
    (= 'lead_analyst:v1') would wrongly hide live ETF verdicts + demo research."""
    # 1. A FRESHER ship-dark engine row must NOT win over an older LA row.
    _insert_research_row(
        db_engine, "P1", {"variant_perception": "ENGINEROW_LEAK"},
        model_version="expectations_engine:v1", run_ts="2026-07-03T00:00:00Z",
        thesis="engine thesis must not surface")
    _insert_research_row(
        db_engine, "P1", {"variant_perception": "LAROW_OK"},
        model_version="lead_analyst:v1", run_ts="2026-07-02T00:00:00Z",
        thesis="la thesis should surface")
    block = build_symbol_context_block("P1")
    assert block is not None
    assert "LAROW_OK" in block          # LA row served
    assert "ENGINEROW_LEAK" not in block  # ship-dark engine row excluded

    # 2. An etf_verdict_* row must still be served (not hidden by an allowlist).
    _insert_research_row(
        db_engine, "SPY", {"variant_perception": "ETF_VERDICT_OK"},
        model_version="etf_verdict_v1", run_ts="2026-07-01T00:00:00Z")
    etf_block = build_symbol_context_block("SPY")
    assert etf_block is not None and "ETF_VERDICT_OK" in etf_block

    # 3. A demo-style NULL-model_version row must still be served.
    _insert_research_row(
        db_engine, "DMO", {"variant_perception": "DEMO_OK"},
        model_version=None, run_ts="2026-07-01T00:00:00Z")
    demo_block = build_symbol_context_block("DMO")
    assert demo_block is not None and "DEMO_OK" in demo_block

    # 4. A ship-dark-engine-ONLY symbol resolves to no context (excluded).
    _insert_research_row(
        db_engine, "P3", {"variant_perception": "ENGINE_ONLY"},
        model_version="expectations_engine:v1", run_ts="2026-07-03T00:00:00Z")
    assert build_symbol_context_block("P3") is None


@pytest.mark.integration
def test_bullets_fallback_to_plain_bull_cases_when_champion_absent(db_engine):
    # Some legacy rows have bull_cases but not bull_champion — builder
    # should surface the plain-text bullets as a graceful fallback.
    _insert_research_row(db_engine, "LEG", {
        "bull_cases": [
            {"title": "Moat case", "body": "Defensible network-effect moat."},
        ],
        "bear_cases": [
            {"title": "Regulation case", "body": "Pending antitrust review."},
        ],
    })
    block = build_symbol_context_block("LEG")
    assert block is not None
    assert "Bull cases:" in block
    assert "Moat case" in block
    assert "Bear cases:" in block
    assert "Regulation case" in block
