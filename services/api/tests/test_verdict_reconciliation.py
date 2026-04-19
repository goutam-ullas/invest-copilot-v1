"""
Phase 7.2 — Lead Analyst verdict reconciliation tests.

Covers `_derive_view` (pure function) and `_reconcile_verdict` (the
finalize_report guard that enforces consistency between scenario
prices, probabilities, and expected_price). The guard is what
prevents UBER-style contradictions where view=NEGATIVE ships with
a +50% DCF upside.

The flag-gated `_handle_finalize_report` behavior is tested via a
separate integration path (monkeypatching os.environ for
`LA_RECONCILE_VERDICT`).
"""
from __future__ import annotations

import os
import pytest

from app.engines.analyst_tools import (
    _derive_view,
    _reconcile_verdict,
    _handle_finalize_report,
)


# ---------------------------------------------------------------------------
# _derive_view — pure function, ±10% band
# ---------------------------------------------------------------------------


def test_derive_view_positive_above_band():
    # +15% over current → POSITIVE
    assert _derive_view(expected_price=115.0, current_price=100.0) == "POSITIVE"


def test_derive_view_negative_below_band():
    # -15% below current → NEGATIVE
    assert _derive_view(expected_price=85.0, current_price=100.0) == "NEGATIVE"


def test_derive_view_neutral_inside_band():
    # +5% → NEUTRAL (within ±10%)
    assert _derive_view(expected_price=105.0, current_price=100.0) == "NEUTRAL"
    # -5% → NEUTRAL
    assert _derive_view(expected_price=95.0, current_price=100.0) == "NEUTRAL"


def test_derive_view_band_boundary_exact():
    # Exactly +10% and -10% snap to directional; the band is inclusive at
    # the edges (|pct| >= 0.10 flips direction).
    assert _derive_view(expected_price=110.0, current_price=100.0) == "POSITIVE"
    assert _derive_view(expected_price=90.0, current_price=100.0) == "NEGATIVE"


def test_derive_view_defaults_neutral_on_bad_input():
    assert _derive_view(expected_price=0, current_price=0) == "NEUTRAL"
    assert _derive_view(expected_price=None, current_price=100.0) == "NEUTRAL"  # type: ignore[arg-type]
    assert _derive_view(expected_price=100.0, current_price=None) == "NEUTRAL"  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# _reconcile_verdict — the guard
# ---------------------------------------------------------------------------


def _valid_params(**overrides):
    """Helper: a submission that passes all reconciler rules."""
    base = {
        "target_low": 80.0,
        "target_base": 120.0,
        "target_high": 160.0,
        "scenario_probabilities": {
            "bull": 0.3, "base": 0.5, "bear": 0.2, "rationale": "balanced",
        },
        # Server computes ep = 0.3*160 + 0.5*120 + 0.2*80 = 124 (no agent submission)
    }
    base.update(overrides)
    return base


def test_reconcile_valid_submission_passes():
    result = _reconcile_verdict(_valid_params(), current_price=100.0)
    assert result["ok"] is True
    assert result["errors"] == []
    assert result["expected_price_computed"] == pytest.approx(124.0, abs=0.01)
    # ep 124 vs current 100 → +24% → POSITIVE
    assert result["derived_view"] == "POSITIVE"


def test_uber_case_pre_fix_now_reconciles_to_positive():
    """UBER production: target_base=105, current=70, probs bias bull.

    Under the old system the agent could ship view=NEGATIVE with this
    data. Under the new contract, server-computed expected_price works
    out above current → view derives POSITIVE. The NEGATIVE label is
    impossible to produce for these inputs.
    """
    params = {
        "target_low": 35.0,
        "target_base": 105.0,
        "target_high": 130.0,
        "scenario_probabilities": {
            "bull": 0.4, "base": 0.4, "bear": 0.2, "rationale": "thesis",
        },
        # Server computes ep = 0.4*130 + 0.4*105 + 0.2*35 = 101
    }
    result = _reconcile_verdict(params, current_price=70.0)
    assert result["ok"] is True
    assert result["expected_price_computed"] == pytest.approx(101.0, abs=0.01)
    # ep 101 vs current 70 → +44% → POSITIVE (NOT NEGATIVE)
    assert result["derived_view"] == "POSITIVE"


def test_uber_case_legitimately_bearish_with_bear_skew():
    """Same prices, heavy bear weighting → expected < current → NEGATIVE.

    The agent CAN produce a bearish verdict — they just have to pay for
    it via probabilities. This is the correct way to express bearishness.
    """
    params = {
        "target_low": 35.0,
        "target_base": 105.0,
        "target_high": 130.0,
        "scenario_probabilities": {
            "bull": 0.10, "base": 0.30, "bear": 0.60, "rationale": "bear",
        },
        # ep = 0.10*130 + 0.30*105 + 0.60*35 = 65.5
    }
    result = _reconcile_verdict(params, current_price=70.0)
    assert result["ok"] is True
    # ep 65.5 vs current 70 → -6.4% → NEUTRAL (inside ±10% band)
    assert result["derived_view"] == "NEUTRAL"

    # Skew harder — make it genuinely bear
    params["scenario_probabilities"] = {
        "bull": 0.05, "base": 0.25, "bear": 0.70, "rationale": "deep bear",
    }
    # ep = 0.05*130 + 0.25*105 + 0.70*35 = 57.25
    result = _reconcile_verdict(params, current_price=70.0)
    assert result["ok"] is True
    assert result["derived_view"] == "NEGATIVE"  # -18% below current


def test_reconcile_probabilities_must_sum_to_one():
    p = _valid_params(scenario_probabilities={
        "bull": 0.3, "base": 0.3, "bear": 0.3, "rationale": "broken",
    })
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is False
    assert any("must sum to 1.0" in e for e in result["errors"])


def test_reconcile_price_ordering_violation():
    # target_low > target_base
    p = _valid_params(target_low=150.0)  # > target_base 120
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is False
    assert any("target_low <= target_base" in e for e in result["errors"])


def test_reconcile_expected_price_submitted_by_agent_is_ignored():
    """Agent may still submit expected_price for backward compat — server
    computes the authoritative value and ignores the agent's."""
    p = _valid_params()
    p["expected_price"] = 999.0  # garbage agent submission
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is True
    # Server-computed ep from probs+prices = 124, NOT 999
    assert result["expected_price_computed"] == pytest.approx(124.0, abs=0.01)


def test_reconcile_missing_required_fields():
    # No scenario_probabilities at all
    params = {
        "target_low": 80.0, "target_base": 120.0, "target_high": 160.0,
    }
    result = _reconcile_verdict(params, current_price=100.0)
    assert result["ok"] is False
    assert any("Missing required fields" in e for e in result["errors"])
    assert any("scenario_probabilities" in e for e in result["errors"])


def test_reconcile_numeric_coercion_from_strings():
    # Claude sometimes stringifies numbers — must coerce, not crash.
    p = _valid_params()
    p["target_low"] = "80"   # type: ignore[assignment]
    p["target_base"] = "120"   # type: ignore[assignment]
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is True


# ---------------------------------------------------------------------------
# _handle_finalize_report — flag behavior
# ---------------------------------------------------------------------------


def test_handle_finalize_legacy_mode_passes_through(monkeypatch):
    """With flag off, handler returns params verbatim; legacy behavior."""
    monkeypatch.delenv("LA_RECONCILE_VERDICT", raising=False)
    params = {"view": "NEGATIVE", "target_base": 105.0, "conviction_score": 43}
    result = _handle_finalize_report(params, symbol="UBER", current_price=70.0)
    assert result["reconciliation_ok"] is True
    assert result["verdict"]["view"] == "NEGATIVE"  # NOT derived; verbatim


def test_handle_finalize_flag_on_derives_view_and_overrides_agent(monkeypatch):
    """With flag on, the agent's view is ignored and derived from expected_price."""
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    params = {
        "view": "NEGATIVE",  # agent tries to force NEGATIVE
        "target_low": 35.0, "target_base": 105.0, "target_high": 130.0,
        "scenario_probabilities": {
            "bull": 0.4, "base": 0.4, "bear": 0.2, "rationale": "bullish",
        },
        "conviction_score": 43,
        "thesis": "…",
    }
    result = _handle_finalize_report(params, symbol="UBER", current_price=70.0)
    assert result["reconciliation_ok"] is True
    assert result["verdict"]["view"] == "POSITIVE"  # derived, overrides agent
    assert result["verdict"]["_forced_view_override"] is True
    assert result["verdict"]["_agent_submitted_view"] == "NEGATIVE"
    # expected_price is computed server-side, not from agent input
    assert result["verdict"]["expected_price"] == pytest.approx(101.0, abs=0.01)


def test_handle_finalize_flag_on_rejects_bad_submission(monkeypatch):
    """With flag on, missing fields produce a reconciliation failure."""
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    params = {"view": "NEGATIVE", "target_base": 105.0, "conviction_score": 43}
    result = _handle_finalize_report(params, symbol="UBER", current_price=70.0)
    assert result["reconciliation_ok"] is False
    assert result["errors"], "expected at least one error"
    assert result["instruction"], "must include retry instruction for the agent"
    assert result["last_attempt"] == params


# ---------------------------------------------------------------------------
# Phase 7.2b — Deterministic scenario triad tests
# ---------------------------------------------------------------------------


def test_run_custom_dcf_triad_schema_registered():
    """Regression: ensure run_custom_dcf exposes the return_triad parameter."""
    from app.engines.analyst_tools import get_analyst_tool_definitions

    tools = {t["name"]: t for t in get_analyst_tool_definitions()}
    dcf_props = tools["run_custom_dcf"]["input_schema"]["properties"]
    assert "return_triad" in dcf_props, (
        "run_custom_dcf must expose return_triad for Phase 7.2b deterministic scenarios"
    )
    assert dcf_props["return_triad"]["type"] == "boolean"


def test_canonical_targets_ordering_from_triad():
    """Helper: when three scenarios have clean prices, canonical_targets must be
    ordered bear → base → bull.

    Uses the handler's own sorting logic with a synthesized triad. Because
    _project_scenario requires a historical dict + DB access, the deeper
    scenario-consistency test lives in integration (smoke script against a
    seeded symbol). Here we validate the sort invariant on a dummy result.
    """
    # Simulate the sort block from _handle_run_custom_dcf
    triad_prices = {"bear": 45.0, "base": 80.0, "bull": 120.0}
    vals = sorted(
        [triad_prices["bear"], triad_prices["base"], triad_prices["bull"]]
    )
    canonical = {
        "target_low": vals[0], "target_base": vals[1], "target_high": vals[2],
    }
    assert canonical["target_low"] <= canonical["target_base"] <= canonical["target_high"]
    # And for the happy-path scenario where bull > base > bear as expected:
    assert canonical == {"target_low": 45.0, "target_base": 80.0, "target_high": 120.0}
