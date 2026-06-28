"""Tests for the verdict-coherence gate (Layer 3) — the scenario-probability
grounding check that rejects a variant_perception citing a scenario WEIGHT its
own scenario_probabilities does not have (the NVDA '78% bull leg' vs actual 45%
class). The gate is flag-gated (LA_VARIANT_COHERENCE_GATE off/1/dry_run) and
must never raise."""
from __future__ import annotations

import pytest

import app.engines.analyst_tools as at

NVDA_VP = (
    "Consensus prices NVIDIA as a hardware cycle, underweighting two catalysts. "
    "Our view: the market mistakes durable platform demand for a peaking "
    "accelerator cycle, leaving the 78.1% bull leg materially underweighted "
    "versus the 23%-probability custom-silicon bear."
)
NVDA_PROBS = {"bull": 0.454, "base": 0.316, "bear": 0.23}


def _gate(monkeypatch, mode, vp=NVDA_VP, probs=NVDA_PROBS, symbol="NVDA"):
    monkeypatch.setenv("LA_VARIANT_COHERENCE_GATE", mode)
    monkeypatch.delenv("LA_CONSENSUS_DELTA_GATE_SYMBOLS", raising=False)
    return at._variant_scenario_prob_grounding_gate(
        {"variant_perception": vp, "scenario_probabilities": probs}, symbol
    )


def test_catches_fabricated_bull_weight(monkeypatch):
    # 78.1% bull cited vs actual 45.4% → 33pp off → rejected (enforce mode).
    errs = _gate(monkeypatch, "1")
    assert errs and any("bull" in e and "78" in e for e in errs)
    # the matching 23% bear must NOT be flagged.
    assert not any("bear" in e for e in errs)


def test_dry_run_evaluates_but_does_not_reject(monkeypatch):
    assert _gate(monkeypatch, "2") == []   # dry_run → telemetry only, no errors
    assert _gate(monkeypatch, "dry_run") == []


def test_off_is_noop(monkeypatch):
    assert _gate(monkeypatch, "0") == []


def test_coherent_weights_pass(monkeypatch):
    vp = "We weight a 45% bull, 32% base, and 23% bear given the custom-silicon risk."
    assert _gate(monkeypatch, "1", vp=vp) == []


def test_rounding_within_tolerance_passes(monkeypatch):
    # 45% claimed vs 45.4% actual → 0.4pp, well inside the 10pp tolerance.
    vp = "Our 45% bull leg dominates the 23% bear."
    assert _gate(monkeypatch, "1", vp=vp) == []


def test_no_scenario_tied_pct_passes(monkeypatch):
    # growth %s with no scenario adjacency must not be mistaken for weights.
    vp = "Revenue compounds 30% as inference TAM runs 2-3x training; margins +200bps."
    assert _gate(monkeypatch, "1", vp=vp) == []


def test_never_raises_on_garbage(monkeypatch):
    monkeypatch.setenv("LA_VARIANT_COHERENCE_GATE", "1")
    for bad in (None, 123, {"variant_perception": None, "scenario_probabilities": "x"},
                {"variant_perception": "70% bull", "scenario_probabilities": {"bull": "nan"}}):
        params = bad if isinstance(bad, dict) else {"variant_perception": bad, "scenario_probabilities": {}}
        assert at._variant_scenario_prob_grounding_gate(params, "X") == []


def test_symbol_scope_restricts(monkeypatch):
    monkeypatch.setenv("LA_VARIANT_COHERENCE_GATE", "1")
    monkeypatch.setenv("LA_CONSENSUS_DELTA_GATE_SYMBOLS", "AAPL,MSFT")
    # NVDA not in scope → no-op even though it would fail
    assert at._variant_scenario_prob_grounding_gate(
        {"variant_perception": NVDA_VP, "scenario_probabilities": NVDA_PROBS}, "NVDA"
    ) == []
