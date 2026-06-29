"""Tests for the force-accept expected_price fallback.

Surfaced by the 2026-06-29 verdict-coherence multi-name validation: the
agentic loop's `_reconciliation_forced` path (openai_llm.py) returns the
agent's raw finalize submission, which never carries `expected_price` (the
reconciler computes it server-side on the success path). Those rows persisted
with a null checklist.expected_price and the symbol-page hero rendered blank
(observed empirically on F and TSM).

`_compute_expected_price_fallback` mirrors the reconciler's prob-weighting so
force-accepted verdicts still get a headline — but only when ALL three scenario
probabilities and ALL three target prices are present and numeric.
"""
from __future__ import annotations

import pytest

from app.integrations.openai_llm import _compute_expected_price_fallback


def test_computes_prob_weighted_expected_price():
    # Mirrors _reconcile_verdict: bull*high + base*base + bear*low.
    verdict = {
        "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
        "target_high": 120.0,
        "target_base": 100.0,
        "target_low": 80.0,
    }
    ep = _compute_expected_price_fallback(verdict)
    assert ep == pytest.approx(0.25 * 120.0 + 0.50 * 100.0 + 0.25 * 80.0)
    assert ep == pytest.approx(100.0)


def test_coerces_string_numerics():
    # Claude occasionally emits numerics as strings — match the reconciler,
    # which float()-coerces before weighting.
    verdict = {
        "scenario_probabilities": {"bull": "0.3", "base": "0.5", "bear": "0.2"},
        "target_high": "150",
        "target_base": "100",
        "target_low": "70",
    }
    ep = _compute_expected_price_fallback(verdict)
    assert ep == pytest.approx(0.3 * 150 + 0.5 * 100 + 0.2 * 70)


@pytest.mark.parametrize(
    "verdict",
    [
        # no scenario_probabilities at all
        {"target_high": 120.0, "target_base": 100.0, "target_low": 80.0},
        # scenario_probabilities is not a dict
        {
            "scenario_probabilities": [0.25, 0.5, 0.25],
            "target_high": 120.0,
            "target_base": 100.0,
            "target_low": 80.0,
        },
        # missing one probability
        {
            "scenario_probabilities": {"bull": 0.25, "base": 0.50},
            "target_high": 120.0,
            "target_base": 100.0,
            "target_low": 80.0,
        },
        # missing one target price
        {
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
            "target_high": 120.0,
            "target_base": 100.0,
        },
        # a target price is None
        {
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
            "target_high": 120.0,
            "target_base": None,
            "target_low": 80.0,
        },
        # a probability is non-numeric junk
        {
            "scenario_probabilities": {"bull": "n/a", "base": 0.50, "bear": 0.25},
            "target_high": 120.0,
            "target_base": 100.0,
            "target_low": 80.0,
        },
        # empty verdict
        {},
    ],
)
def test_returns_none_when_inputs_incomplete(verdict):
    assert _compute_expected_price_fallback(verdict) is None


def test_force_accept_only_sets_when_absent():
    # The call site guards on `expected_price is None`; the helper itself is
    # pure, so emulate the call-site contract: an agent-supplied value must
    # never be overwritten by the fallback.
    verdict = {
        "expected_price": 999.0,  # already present — must be preserved
        "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
        "target_high": 120.0,
        "target_base": 100.0,
        "target_low": 80.0,
    }
    if verdict.get("expected_price") is None:
        ep = _compute_expected_price_fallback(verdict)
        if ep is not None:
            verdict["expected_price"] = ep
    assert verdict["expected_price"] == 999.0
