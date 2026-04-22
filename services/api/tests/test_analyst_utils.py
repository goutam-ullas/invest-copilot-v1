from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.engines.analyst import _json_safe, _merge_signals, _build_idea_payload, _compute_target_range


def test_json_safe_handles_datetime_and_decimal():
    dt = datetime(2024, 1, 2, tzinfo=timezone.utc)
    data = {"when": dt, "value": Decimal("12.34"), "nested": [dt, Decimal("1.0")]}
    out = _json_safe(data)
    assert out["when"] == dt.isoformat()
    assert out["value"] == 12.34
    assert out["nested"][0] == dt.isoformat()
    assert out["nested"][1] == 1.0


def test_merge_signals_prefers_facts_for_quant_conflict():
    llm = {"revenue_trend": {"label": "deteriorating", "confidence": 0.8}}
    facts = {"revenue_trend": {"label": "improving", "confidence": 0.7}}
    merged = _merge_signals(llm, facts)
    assert merged["revenue_trend"]["label"] == "improving"
    assert merged["_conflicts"]["revenue_trend"]["facts"]["label"] == "improving"


def test_build_idea_payload_schema():
    row = {
        "symbol": "TEST",
        "name": "Test Co",
        "sector": "Tech",
        "view": "POSITIVE",
        "conviction": 60,
        "thesis": "Solid fundamentals.\n- Growth\n- Margin",
        "risks": "- Risk A\n- Risk B",
        "evidence_ids": [1, 2],
        "sources_used": "company_docs+company_facts",
        "price_snapshot": {"price": 100.0, "asof_ts": "2024-01-02T00:00:00+00:00", "source": "finnhub"},
        "target_range": {"available": True, "target_base": 120.0},
        "upside_pct": 0.2,
        "model_version": "analyst.py:test",
        "run_ts": "2024-01-02T00:00:00+00:00",
        "checklist_json": {
            "signals_merged": {"revenue_trend": {"label": "improving", "confidence": 0.7}},
            "quotes": [{"doc_id": 1, "quote": "Revenue increased over the period.", "why_it_matters": "Growth"}],
            "sell_side_consensus": {"rating": "BUY", "source": "finnhub"},
            "consensus_comparison": {"model_view": "POSITIVE", "street_view": "BUY", "agreement": "agree"},
        },
    }
    idea = _build_idea_payload(row)
    assert idea["symbol"] == "TEST"
    assert "signals" in idea
    assert "price_snapshot" in idea
    assert "target_range" in idea
    assert "sell_side_consensus" in idea
    assert "consensus_comparison" in idea
    assert "disclosure" in idea


def test_build_idea_payload_surfaces_scenario_fields_phase_7_23l():
    """Phase 7.23l — card needs scenario_probabilities +
    per_scenario_blended_prices + primary_risk + variant_perception +
    thesis on every opportunity payload. Prior bug: card read
    `probability_bull=0.5` default fallback which Math.round()'d to "1 vs
    99 Bear" on every card. Fix: surface the real LA-authored probs."""
    row = {
        "symbol": "NFLX",
        "view": "POSITIVE",
        "conviction": 66,
        "thesis": "Streaming rebound with ad-tier monetization.",
        "target_range": {
            "available": True,
            "target_low": 55.79,
            "target_base": 89.05,
            "target_high": 117.11,
            "expected": 90.82,
            "probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
            "methods": ["lead_analyst_scenarios"],
        },
        "upside_pct": 0.181,
        "primary_risk": "Subscriber saturation in mature markets.",
        "checklist_json": {
            "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
            "per_scenario_blended_prices": {
                "bull": 117.11, "base": 89.05, "bear": 55.79,
            },
            "variant_perception": "Street underprices ad tier.",
        },
        "run_ts": "2026-04-22T03:00:00+00:00",
    }
    idea = _build_idea_payload(row)

    # Scenario probabilities present at top level — the card reads here.
    assert idea["scenario_probabilities"] == {
        "bull": 0.3, "base": 0.5, "bear": 0.2,
    }
    # Dollar targets per scenario.
    assert idea["per_scenario_blended_prices"] == {
        "bull": 117.11, "base": 89.05, "bear": 55.79,
    }
    # Narrative surfacing.
    assert idea["primary_risk"] == "Subscriber saturation in mature markets."
    assert idea["variant_perception"] == "Street underprices ad tier."
    assert idea["thesis"] == "Streaming rebound with ad-tier monetization."

    # probability_bull is now derived from scenario_probabilities, NOT the
    # legacy 0.5 default fallback. This closes the "1 vs 99" render bug.
    assert idea["probability_bull"] == 0.3


def test_build_idea_payload_suppresses_probability_bull_when_no_scenarios():
    """Phase 7.23l — when no LA scenario data AND no debate data, the
    payload MUST emit probability_bull=None so the frontend suppresses
    the bar rather than rendering a fake ("1 vs 99 Bear")."""
    row = {
        "symbol": "FOO",
        "view": "NEUTRAL",
        "conviction": 50,
        "target_range": {"available": False},  # no targets, no probs
        "checklist_json": {},  # no scenario_probabilities either
        "run_ts": "2026-04-22T03:00:00+00:00",
    }
    idea = _build_idea_payload(row)
    assert idea["scenario_probabilities"] is None
    assert idea["per_scenario_blended_prices"] is None
    # Critical: no default 0.5 fallback — frontend suppresses the bar.
    assert idea["probability_bull"] is None


def test_build_idea_payload_derives_scenario_prices_from_target_range_triad():
    """If checklist doesn't have per_scenario_blended_prices explicitly,
    derive from target_range.target_low/base/high (bear/base/bull)."""
    row = {
        "symbol": "BAR",
        "view": "POSITIVE",
        "conviction": 70,
        "target_range": {
            "available": True,
            "target_low": 80,
            "target_base": 100,
            "target_high": 130,
            "probabilities": {"bull": 0.4, "base": 0.4, "bear": 0.2},
        },
        "checklist_json": {
            # no per_scenario_blended_prices key — fallback to triad
        },
        "run_ts": "2026-04-22T03:00:00+00:00",
    }
    idea = _build_idea_payload(row)
    assert idea["per_scenario_blended_prices"] == {
        "bull": 130, "base": 100, "bear": 80,
    }


def test_merge_signals_unknown_behavior():
    llm = {"balance_sheet": {"label": "unknown", "confidence": 0.2}}
    facts = {"balance_sheet": {"label": "strong", "confidence": 0.7}}
    merged = _merge_signals(llm, facts)
    assert merged["balance_sheet"]["label"] == "strong"


def test_target_range_is_volatility_bounded():
    out = _compute_target_range(
        price_snapshot={"price": 100.0},
        valuation={
            "market_cap": 1_000_000_000.0,
            "pe_fwd": 10.0,
            "ps_fwd": 2.0,
            "ev_ebitda": 8.0,
            "latest_fcf": 80_000_000.0,
            "fcf_yield": 0.08,
            "vol_1y": 0.20,
        },
        sector_medians={"pe_fwd": 30.0, "ps_fwd": 3.0, "ev_ebitda": 10.0, "fcf_yield": 0.06},
    )
    if out["available"] is True:
        # max_dev = clamp(1.25 * 0.2, 0.2, 0.8) = 0.25 => [75, 125]
        assert 75.0 <= out["target_low"] <= 125.0
        assert 75.0 <= out["target_base"] <= 125.0
        assert 75.0 <= out["target_high"] <= 125.0
    else:
        assert out["reason"] in {"high_anchor_disagreement", "insufficient_anchors", "implied_move_exceeds_vol_cap"}


def test_target_confidence_penalized_when_anchors_disagree():
    out = _compute_target_range(
        price_snapshot={"price": 100.0},
        valuation={
            "market_cap": 1_000_000_000.0,
            "pe_fwd": 10.0,
            "ps_fwd": 8.0,
            "ev_ebitda": 30.0,
            "latest_fcf": 10_000_000.0,
            "fcf_yield": 0.01,
            "vol_1y": 0.30,
        },
        sector_medians={"pe_fwd": 20.0, "ps_fwd": 2.0, "ev_ebitda": 8.0, "fcf_yield": 0.05},
    )
    assert out["available"] is False
    assert out["reason"] in {"high_anchor_disagreement", "insufficient_anchors", "implied_move_exceeds_vol_cap"}
    assert out["calibration"]["anchor_dispersion"] >= 0.0
    assert 0.30 <= out["confidence"] <= 0.75


def test_target_suppressed_on_single_anchor_low_confidence():
    out = _compute_target_range(
        price_snapshot={"price": 100.0},
        valuation={
            "market_cap": 1_000_000_000.0,
            "pe_fwd": 10.0,
            "ps_fwd": None,
            "ev_ebitda": None,
            "latest_fcf": None,
            "fcf_yield": None,
            "vol_1y": 0.20,
        },
        sector_medians={"pe_fwd": 12.0, "ps_fwd": None, "ev_ebitda": None, "fcf_yield": None},
    )
    assert out["available"] is False
    assert out["reason"] == "insufficient_anchors"
    assert out["confidence"] <= 0.45


def test_target_range_exposes_dcf_assumptions_when_available():
    out = _compute_target_range(
        price_snapshot={"price": 100.0},
        valuation={
            "market_cap": 1_000_000_000.0,
            "pe_fwd": 12.0,
            "ps_fwd": 2.5,
            "ev_ebitda": 9.0,
            "latest_fcf": 90_000_000.0,
            "fcf_yield": 0.09,
            "vol_1y": 0.18,
        },
        sector_medians={"pe_fwd": 15.0, "ps_fwd": 2.8, "ev_ebitda": 10.0, "fcf_yield": 0.07},
        facts_out={
            "facts": {
                "fcf": {"series_preview": [{"fcf": 90_000_000.0}, {"fcf": 84_000_000.0}, {"fcf": 80_000_000.0}]},
                "revenue": {"points": [{"value": 1_000_000_000.0}, {"value": 960_000_000.0}, {"value": 910_000_000.0}]},
            }
        },
    )
    if out["available"] is True:
        assert "assumptions" in out
        assert out["assumptions"]["normalized_fcf"] > 0
        assert 0.08 <= out["assumptions"]["discount_rate"] <= 0.16


def test_target_range_applies_sector_method_policy_financials():
    out = _compute_target_range(
        price_snapshot={"price": 100.0},
        valuation={
            "market_cap": 1_000_000_000.0,
            "pe_fwd": 10.0,
            "ps_fwd": 1.5,
            "ev_ebitda": 9.0,
            "latest_fcf": 90_000_000.0,
            "fcf_yield": 0.09,
            "vol_1y": 0.18,
        },
        sector_medians={"pe_fwd": 14.0, "ps_fwd": 1.8, "ev_ebitda": 11.0, "fcf_yield": 0.06},
        sector="Financial Services",
    )
    if out["available"] is True:
        methods = set(out.get("methods") or [])
        assert "sector_pe" in methods
        assert "dcf_lite" not in methods
        assert "sector_ev_ebitda_proxy" not in methods
    else:
        # If gated, still verify policy was applied.
        assert out.get("sector_policy", {}).get("allowed_methods") == ["earnings_yield", "sector_pe", "sector_ps"]


def test_target_range_supports_normalized_earnings_anchor():
    out = _compute_target_range(
        price_snapshot={"price": 100.0},
        valuation={
            "market_cap": 1_000_000_000.0,
            "pe_fwd": None,
            "ps_fwd": None,
            "ev_ebitda": None,
            "earnings_yield": 0.09,
            "normalized_earnings": 90_000_000.0,
            "latest_fcf": None,
            "fcf_yield": None,
            "vol_1y": 0.20,
        },
        sector_medians={"pe_fwd": None, "ps_fwd": None, "ev_ebitda": None, "earnings_yield": 0.06, "fcf_yield": None},
        sector="Financial Services",
    )
    # Single-anchor cases should be gated, but the method must be visible for auditability.
    assert out["available"] is False
    assert "methods" in out
    assert "earnings_yield" in (out.get("methods") or [])
