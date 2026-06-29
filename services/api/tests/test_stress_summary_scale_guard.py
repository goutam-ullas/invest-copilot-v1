"""Regression guard — persist-time `stress_summary` scale coherence.

`run_scenario_stress` persists a pure single-method DCF band (`_project_scenario`),
which is a DIFFERENT computation from the blended scenario ladder
(`per_scenario_blended_prices`) and the published headline
(`checklist.expected_price`). For names where the market prices growth /
optionality the GAAP-margin DCF can't capture, that pure band collapses far
below spot. The 2026-06-29 verdict-coherence validation surfaced two cases out
of 15 covered names — both semis:

    AMD  → stress expected $13.79 vs $467.51 spot ($537.6 headline) — ~38x low
    AVGO → stress expected $58.44 vs $414.14 spot ($325.3 headline) — ~5.5x low

The other 13 names are in-scale (NVDA stress $274 ≈ 121% of spot; KO $31.52 ≈
39% of spot) and MUST NOT be touched — a blanket rescale would corrupt them.

`_reconcile_stress_summary_scale` re-anchors only the off-scale bands to the
published headline; in-scale bands pass through unchanged. The fixtures below
are the real persisted prod rows (2026-06-28/06-17 analyst_research).
"""
from __future__ import annotations

import pytest

from app.engines.lead_analyst import (
    _reconcile_stress_summary_scale,
    STRESS_SCALE_LO_FRAC,
    STRESS_SCALE_HI_FRAC,
)


# --- Real persisted prod fixtures ------------------------------------------

# AMD — broken: pure DCF band ~$12-15, no risk/reward leg (current_price was
# None at stress time, so upside/downside/rr were never written).
AMD_SS = {
    "max_price": 14.84,
    "min_price": 12.01,
    "mean_price": 13.766666666666666,
    "spread_pct": 0.20556900726392255,
    "expected_price": 13.79,
    "probability_source": "researcher_packet",
    "probability_weights": {"base": 0.31, "bear": 0.26, "bull": 0.43},
    "macro_recession_prob_12m": 0.1512,
}
AMD_SPOT, AMD_HEADLINE = 467.51, 537.6

# AVGO — broken at 14.1% of spot. This is the case the FRONTEND `sanePrice`
# 10%-of-spot guard FAILS to catch ($58.44 > 0.10*$414.14 = $41.41), which is
# why the backend guard uses a tighter 25% lower bound.
AVGO_SS = {
    "max_price": 83.25,
    "min_price": 42.24,
    "mean_price": 58.71333333333333,
    "spread_pct": 0.6984784830248666,
    "expected_price": 58.44,
    "probability_source": "researcher_packet",
    "probability_weights": {"base": 0.3641, "bear": 0.3155, "bull": 0.3202},
}
AVGO_SPOT, AVGO_HEADLINE = 414.14, 325.2934

# NVDA — in-scale (121% of spot). MUST pass through unchanged.
NVDA_SS = {
    "max_price": 335.75,
    "min_price": 191.82,
    "mean_price": 260.96999999999997,
    "spread_pct": 0.5515193317239531,
    "expected_price": 274.44,
    "probability_source": "researcher_packet",
    "probability_weights": {"base": 0.3605, "bear": 0.2246, "bull": 0.4149},
}
NVDA_SPOT, NVDA_HEADLINE = 215.33, 258.7484

# KO — in-scale at 39% of spot (above the 25% floor). MUST pass through.
KO_SS = {
    "max_price": 38.55,
    "min_price": 24.49,
    "mean_price": 31.99,
    "spread_pct": 0.4395123476086277,
    "expected_price": 31.52,
    "probability_source": "researcher_packet",
    "probability_weights": {"base": 0.5, "bear": 0.3002, "bull": 0.1998},
}
KO_SPOT, KO_HEADLINE = 81.48, 74.8216


# --- Off-scale names get re-anchored to the headline -----------------------


def test_amd_offscale_band_reanchored_to_headline():
    out = _reconcile_stress_summary_scale(AMD_SS, AMD_SPOT, AMD_HEADLINE)
    assert out is not AMD_SS  # corrected → a copy, original untouched
    assert out["_scale_corrected"] is True
    assert out["_scale_uncorrected_expected_price"] == 13.79
    # expected_price lands exactly on the headline.
    assert out["expected_price"] == pytest.approx(AMD_HEADLINE, abs=0.5)
    # All four price fields are now on the spot/headline scale.
    for k in ("min_price", "max_price", "mean_price", "expected_price"):
        assert 0.25 * AMD_SPOT <= out[k] <= 4.0 * AMD_SPOT
    # Band ordering + shape (spread) preserved through the uniform rescale.
    assert out["min_price"] < out["mean_price"] < out["max_price"]
    assert out["spread_pct"] == AMD_SS["spread_pct"]
    # The original AMD row had no risk/reward leg — we must NOT invent one.
    assert "upside_pct" not in out
    assert "risk_reward_ratio" not in out
    # Non-price metadata is carried through verbatim.
    assert out["probability_weights"] == AMD_SS["probability_weights"]
    assert out["probability_source"] == "researcher_packet"


def test_avgo_offscale_band_caught_where_frontend_guard_fails():
    # Prove the band slips past the frontend's 10%-of-spot guard...
    assert AVGO_SS["expected_price"] > 0.10 * AVGO_SPOT
    # ...but is caught by the backend's 25% floor.
    assert AVGO_SS["expected_price"] < STRESS_SCALE_LO_FRAC * AVGO_SPOT
    out = _reconcile_stress_summary_scale(AVGO_SS, AVGO_SPOT, AVGO_HEADLINE)
    assert out["_scale_corrected"] is True
    assert out["expected_price"] == pytest.approx(AVGO_HEADLINE, abs=0.5)
    assert out["min_price"] < out["max_price"]


# --- In-scale (working) names are byte-identical, untouched ----------------


@pytest.mark.parametrize(
    "ss, spot, headline",
    [
        (NVDA_SS, NVDA_SPOT, NVDA_HEADLINE),
        (KO_SS, KO_SPOT, KO_HEADLINE),
    ],
)
def test_inscale_names_pass_through_unchanged(ss, spot, headline):
    out = _reconcile_stress_summary_scale(ss, spot, headline)
    assert out is ss  # same object — no copy, no mutation
    assert "_scale_corrected" not in out


def test_boundary_at_25pct_is_inscale():
    """A band exactly at 25% of spot is the inclusive lower edge → untouched."""
    spot = 100.0
    ss = {"expected_price": 25.0, "min_price": 24.0, "max_price": 26.0,
          "mean_price": 25.0, "spread_pct": 0.08}
    out = _reconcile_stress_summary_scale(ss, spot, headline=98.0)
    assert out is ss
    # Just below the edge → corrected.
    ss2 = dict(ss, expected_price=24.0, mean_price=24.0)
    out2 = _reconcile_stress_summary_scale(ss2, spot, headline=98.0)
    assert out2.get("_scale_corrected") is True


# --- Re-anchoring recomputes a stale risk/reward leg when present ----------


def test_reanchor_recomputes_present_risk_reward_leg():
    spot, headline = 400.0, 420.0
    ss = {
        "min_price": 10.0, "max_price": 14.0, "mean_price": 12.0,
        "expected_price": 12.0, "spread_pct": 0.33,
        # stale spot-relative legs (computed when the band was ~$12)
        "current_price": 400.0, "upside_pct": -0.965,
        "downside_pct": 0.975, "risk_reward_ratio": -0.99,
    }
    out = _reconcile_stress_summary_scale(ss, spot, headline)
    assert out["_scale_corrected"] is True
    factor = headline / 12.0
    assert out["max_price"] == pytest.approx(14.0 * factor, abs=0.01)
    # Recomputed from the re-anchored bull/bear vs spot — no longer ~-96%.
    bull = out["max_price"]
    assert out["upside_pct"] == pytest.approx((bull - spot) / spot, abs=1e-4)
    assert out["upside_pct"] > 0  # bull now above spot


# --- No sane headline → drop the broken absolute prices (skip) -------------


def test_offscale_without_sane_headline_drops_prices():
    out = _reconcile_stress_summary_scale(AMD_SS, AMD_SPOT, headline=None)
    assert out["_scale_corrected"] is True
    assert out["_scale_dropped"] is True
    for k in ("min_price", "max_price", "mean_price", "expected_price"):
        assert k not in out
    # Probabilities / spread are retained for the panel.
    assert out["probability_weights"] == AMD_SS["probability_weights"]
    assert out["spread_pct"] == AMD_SS["spread_pct"]


def test_garbage_headline_is_not_used_as_anchor():
    # A headline that is itself off-scale must not be anchored to → drop.
    out = _reconcile_stress_summary_scale(AMD_SS, AMD_SPOT, headline=9.0)
    assert out["_scale_dropped"] is True


# --- Robustness: never raise, pass through on missing reference ------------


@pytest.mark.parametrize("bad", [None, "not-a-dict", 42, []])
def test_non_dict_passes_through(bad):
    assert _reconcile_stress_summary_scale(bad, 100.0, 100.0) is bad


def test_no_spot_reference_passes_through():
    # No persist-time spot AND no stress-time current_price → can't assess.
    out = _reconcile_stress_summary_scale(AMD_SS, None, AMD_HEADLINE)
    assert out is AMD_SS


def test_falls_back_to_stress_time_current_price_for_spot():
    ss = dict(AMD_SS, current_price=467.51)
    out = _reconcile_stress_summary_scale(ss, None, AMD_HEADLINE)
    assert out["_scale_corrected"] is True


def test_default_thresholds_are_25pct_and_4x():
    assert STRESS_SCALE_LO_FRAC == 0.25
    assert STRESS_SCALE_HI_FRAC == 4.0
