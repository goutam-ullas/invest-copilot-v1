"""
View-vs-target divergence guard tests.

Covers `_compute_view_target_divergence` (the additive guard that flags
verdicts whose headline `view` contradicts the probability-weighted
expected return) plus its wiring into `_handle_finalize_report` for both
the legacy (LA_RECONCILE_VERDICT off) and reconcile-on paths.

Motivation: production verdicts shipped self-contradictory cards — CDE
view=NEUTRAL with target_base $25.72 vs ~$17.63 spot (+46%), RDDT "fair
value"/NEUTRAL with ~+60% upside. The guard surfaces that tension instead
of hiding it; it never flips the view.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import (
    _compute_view_target_divergence,
    _prob_weighted_expected_price,
    _handle_finalize_report,
)


@pytest.fixture(autouse=True)
def _guard_on(monkeypatch):
    # Default-on, but make the flag explicit so the suite is deterministic
    # regardless of the ambient environment.
    monkeypatch.setenv("LA_VIEW_DIVERGENCE_GUARD", "1")
    monkeypatch.delenv("LA_VIEW_DIVERGENCE_PCT", raising=False)


# ---------------------------------------------------------------------------
# _prob_weighted_expected_price — source preference
# ---------------------------------------------------------------------------


def test_prefers_explicit_expected_price():
    v = {"expected_price": 28.5, "target_base": 99.0}
    assert _prob_weighted_expected_price(v) == pytest.approx(28.5)


def test_computes_from_probs_when_no_expected_price():
    v = {
        "target_low": 10.0, "target_base": 25.0, "target_high": 40.0,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
    }
    # 0.3*40 + 0.5*25 + 0.2*10 = 26.5
    assert _prob_weighted_expected_price(v) == pytest.approx(26.5)


def test_falls_back_to_target_base():
    v = {"target_base": 25.72}
    assert _prob_weighted_expected_price(v) == pytest.approx(25.72)


def test_returns_none_when_nothing_usable():
    assert _prob_weighted_expected_price({}) is None


# ---------------------------------------------------------------------------
# _compute_view_target_divergence — the guard
# ---------------------------------------------------------------------------


def test_cde_case_neutral_with_large_upside_flags():
    """CDE production: NEUTRAL but probability-weighted ~$28.5 vs $17.63."""
    v = {
        "view": "NEUTRAL",
        "expected_price": 28.5,
        "target_low": 17.0, "target_base": 25.72, "target_high": 40.0,
    }
    flag = _compute_view_target_divergence(v, current_price=17.63)
    assert flag is not None
    assert flag["view"] == "NEUTRAL"
    assert flag["direction"] == "upside"
    assert flag["expected_return_pct"] == pytest.approx((28.5 - 17.63) / 17.63, abs=1e-4)
    assert "NEUTRAL" in flag["reason"]


def test_neutral_with_aligned_target_does_not_flag():
    # Expected within ±20% of spot → no divergence.
    v = {"view": "NEUTRAL", "expected_price": 105.0}
    assert _compute_view_target_divergence(v, current_price=100.0) is None


def test_positive_view_with_downside_flags_sign_mismatch():
    v = {"view": "POSITIVE", "expected_price": 70.0}
    flag = _compute_view_target_divergence(v, current_price=100.0)
    assert flag is not None
    assert flag["direction"] == "downside"


def test_negative_view_with_upside_flags_sign_mismatch():
    v = {"view": "NEGATIVE", "expected_price": 140.0}
    flag = _compute_view_target_divergence(v, current_price=100.0)
    assert flag is not None
    assert flag["direction"] == "upside"


def test_positive_view_with_upside_is_consistent():
    v = {"view": "POSITIVE", "expected_price": 140.0}
    assert _compute_view_target_divergence(v, current_price=100.0) is None


def test_threshold_is_configurable(monkeypatch):
    v = {"view": "NEUTRAL", "expected_price": 115.0}  # +15%
    # Default 20% → no flag.
    assert _compute_view_target_divergence(v, current_price=100.0) is None
    # Lower threshold to 10% → flags.
    monkeypatch.setenv("LA_VIEW_DIVERGENCE_PCT", "0.10")
    flag = _compute_view_target_divergence(v, current_price=100.0)
    assert flag is not None
    assert flag["threshold_pct"] == pytest.approx(0.10)


def test_disabled_flag_returns_none(monkeypatch):
    monkeypatch.setenv("LA_VIEW_DIVERGENCE_GUARD", "0")
    v = {"view": "NEUTRAL", "expected_price": 28.5}
    assert _compute_view_target_divergence(v, current_price=17.63) is None


def test_missing_current_price_returns_none():
    v = {"view": "NEUTRAL", "expected_price": 28.5}
    assert _compute_view_target_divergence(v, current_price=None) is None
    assert _compute_view_target_divergence(v, current_price=0) is None


def test_no_raise_on_garbage_inputs():
    v = {"view": "NEUTRAL", "expected_price": "not-a-number"}
    # Falls back through sources, finds nothing usable → None, no raise.
    assert _compute_view_target_divergence(v, current_price=100.0) is None


# ---------------------------------------------------------------------------
# _handle_finalize_report wiring
# ---------------------------------------------------------------------------
#
# The legacy path still runs the upstream quality_narrative +
# narrative_sensitivity_drivers gates before short-circuiting, so the
# integration params must satisfy them to reach the divergence annotation.

_VALID_QUALITY_NARRATIVE = (
    "Revenue grew 18% to $1.2B over the trailing 12 months while operating "
    "margin expanded 240bps to 11.5%. Free cash flow reached $180M, up from "
    "$95M a year prior, and net debt fell to 1.2x EBITDA. Share count declined "
    "3% via buybacks and the dividend payout ratio held at 35%."
)

# Scaffolding only — see the note in test_falsifier_synthesis. `maps_to` is the
# judgement the agent is asked for; the magnitude is measured, not asserted.
_VALID_DRIVERS = [
    {"name": "Production volume FY27", "mechanism": "Higher mined ounces lift revenue per the guidance range.", "maps_to": "base_growth", "direction": "up", "source": "scenario_assumptions"},
    {"name": "Realized gold price", "mechanism": "Spot price changes flow through to margin and cash flow.", "maps_to": "margin_y5", "direction": "up", "source": "scenario_assumptions"},
    {"name": "Unit cash cost AISC", "mechanism": "Rising all-in sustaining cost compresses operating margin.", "maps_to": "margin_y5", "direction": "down", "source": "filing_risk_factors"},
    {"name": "Capex on expansion", "mechanism": "Elevated growth capex reduces near-term free cash flow.", "maps_to": "base_growth", "direction": "down", "source": "filing_risk_factors"},
]


def test_legacy_path_annotates_divergence(monkeypatch):
    """Reconcile off: agent picks view freely. NEUTRAL + big target → flag."""
    monkeypatch.delenv("LA_RECONCILE_VERDICT", raising=False)
    params = {
        "view": "NEUTRAL",
        "target_low": 17.0, "target_base": 25.72, "target_high": 40.0,
        "scenario_probabilities": {"bull": 0.4, "base": 0.4, "bear": 0.2},
        "conviction_score": 62,
        "quality_narrative": _VALID_QUALITY_NARRATIVE,
        "narrative_sensitivity_drivers": _VALID_DRIVERS,
    }
    result = _handle_finalize_report(params, symbol="CDE", current_price=17.63)
    assert result["reconciliation_ok"] is True, result.get("errors")
    assert result["verdict"]["view"] == "NEUTRAL"  # unchanged — additive
    div = result["verdict"].get("_view_target_divergence")
    assert div is not None
    assert div["direction"] == "upside"


def test_legacy_path_no_flag_when_consistent(monkeypatch):
    monkeypatch.delenv("LA_RECONCILE_VERDICT", raising=False)
    params = {
        "view": "NEUTRAL",
        "target_low": 90.0, "target_base": 102.0, "target_high": 115.0,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
        "quality_narrative": _VALID_QUALITY_NARRATIVE,
        "narrative_sensitivity_drivers": _VALID_DRIVERS,
    }
    result = _handle_finalize_report(params, symbol="XYZ", current_price=100.0)
    assert result["reconciliation_ok"] is True, result.get("errors")
    assert "_view_target_divergence" not in result["verdict"]
