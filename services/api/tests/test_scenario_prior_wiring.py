"""Phase 1 anchor+tilt wiring tests for assumptions_researcher.

Verifies that packet_to_run_overrides() treats the per-symbol prior as the
ANCHOR and applies the Haiku researcher's scenario_probabilities as a BOUNDED
tilt (capped at LA_RESEARCHER_TILT_CAP) on top — NOT as an absolute
replacement. This was the bug: the per-symbol prior only fired in the
`bull is None` fallback, so the researcher's near-flat output always won and
every symbol clustered at 25/50/25.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.engines import assumptions_researcher as ar


def _identity_macro(bull, base, bear, sector):
    return bull, base, bear, []


def _identity_event(bull, base, bear, *, symbol=None, sector=None):
    return bull, base, bear, []


@pytest.fixture(autouse=True)
def _no_overlays():
    """Neutralize macro/event overlays + enrichment so we isolate anchor+tilt."""
    with patch.object(ar, "_apply_macro_tilt", _identity_macro), \
         patch.object(ar, "_apply_event_overlay", _identity_event), \
         patch("app.engines.symbol_enrichment.get_enriched_symbols", lambda syms: {}):
        yield


def _probs(packet):
    out = ar.packet_to_run_overrides(packet)
    return out["scenario_probabilities"]


def test_baseline_is_anchor_when_researcher_flat():
    """Researcher emits flat 25/50/25 → output should track the baseline."""
    baseline = {"bull": 0.40, "base": 0.40, "bear": 0.20,
                "features_available": 6, "rationale": "high momentum"}
    with patch("app.engines.scenario_prior.compute_per_symbol_prior",
               return_value=baseline):
        sp = _probs({
            "symbol": "NVDA",
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
        })
    v = sp["value"]
    assert v["bull"] == pytest.approx(0.40, abs=0.02)
    assert v["bear"] == pytest.approx(0.20, abs=0.02)
    assert "per_symbol_prior_v1" in sp_source(sp)


def test_researcher_tilt_is_bounded():
    """A wildly bullish researcher cannot move more than the cap off anchor."""
    baseline = {"bull": 0.30, "base": 0.50, "bear": 0.20,
                "features_available": 6, "rationale": "neutral-ish"}
    # default LA_RESEARCHER_TILT_CAP is 0.12
    with patch("app.engines.scenario_prior.compute_per_symbol_prior",
               return_value=baseline):
        sp = _probs({
            "symbol": "ABC",
            # researcher screams bull: +35pp bull, -15pp bear vs flat
            "scenario_probabilities": {"bull": 0.60, "base": 0.30, "bear": 0.10},
        })
    v = sp["value"]
    # delta_bull capped at +0.12 → 0.30 + 0.12 = 0.42 (NOT 0.30 + 0.35)
    assert v["bull"] == pytest.approx(0.42, abs=0.02)
    # delta_bear capped at -0.12 → 0.20 - 0.12 = 0.08
    assert v["bear"] == pytest.approx(0.08, abs=0.02)
    assert v["bull"] < 0.55  # would-be uncapped value blocked


def test_baseline_drives_when_researcher_absent():
    """No researcher probs at all → output is the pure baseline."""
    baseline = {"bull": 0.34, "base": 0.42, "bear": 0.24,
                "features_available": 5, "rationale": "x"}
    with patch("app.engines.scenario_prior.compute_per_symbol_prior",
               return_value=baseline):
        sp = _probs({"symbol": "ABC"})  # no scenario_probabilities key
    v = sp["value"]
    assert v["bull"] == pytest.approx(0.34, abs=0.01)
    assert v["base"] == pytest.approx(0.42, abs=0.01)
    assert v["bear"] == pytest.approx(0.24, abs=0.01)


def test_flat_fallback_when_no_baseline_and_flat_researcher():
    """Baseline None + flat researcher → legacy 25/50/25."""
    with patch("app.engines.scenario_prior.compute_per_symbol_prior",
               return_value=None):
        sp = _probs({
            "symbol": "NEWIPO",
            "scenario_probabilities": {"bull": 0.25, "base": 0.50, "bear": 0.25},
        })
    v = sp["value"]
    assert v["bull"] == pytest.approx(0.25, abs=0.02)
    assert v["base"] == pytest.approx(0.50, abs=0.02)
    assert v["bear"] == pytest.approx(0.25, abs=0.02)
    assert "default_prior" in sp_source(sp)


def test_probs_sum_to_one_and_record_both_sources():
    baseline = {"bull": 0.30, "base": 0.45, "bear": 0.25,
                "features_available": 6, "rationale": "r"}
    with patch("app.engines.scenario_prior.compute_per_symbol_prior",
               return_value=baseline):
        sp = _probs({
            "symbol": "ABC",
            "scenario_probabilities": {"bull": 0.35, "base": 0.45, "bear": 0.20},
        })
    v = sp["value"]
    assert v["bull"] + v["base"] + v["bear"] == pytest.approx(1.0, abs=1e-6)
    # rationale should mention both the baseline and the researcher tilt
    assert "baseline" in (sp["rationale"] or "").lower()
    assert "tilt" in (sp["rationale"] or "").lower()


def sp_source(sp):
    """packet_to_run_overrides stores the provenance under the 'source' key
    (e.g. 'per_symbol_prior_v1[6feat]+researcher_tilt')."""
    return sp.get("source") or ""
