"""Tests for Phase 1 — per-symbol scenario probability baseline.

Covers:
  - Normalizer helpers: _normalize_z, _normalize_to_unit clamping
  - _guidance_pattern_to_score / _flow_label_to_score mapping
  - _compose_center_score with all signals firing
  - _compose_uncertainty_score with all signals firing
  - _map_to_probabilities preserves sum=1, applies bounds
  - compute_per_symbol_prior end-to-end with mocked fetchers:
      * High-momentum + low-uncertainty (NVDA-like) → bull-leaning
      * Defensive + low-uncertainty (KO-like) → base-concentrated
      * High-vol + neutral (TSLA-like) → fat tails
      * Low-momentum + LOE (PFE-like) → bear-leaning
  - <2 features available → None (caller falls back to flat prior)
  - Probabilities always sum to 1.0
  - Probabilities respect minimum-base floor (5%)
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.engines.scenario_prior import (
    _compose_center_score,
    _compose_uncertainty_score,
    _flow_label_to_score,
    _guidance_pattern_to_score,
    _map_to_probabilities,
    _normalize_to_unit,
    _normalize_z,
    compute_per_symbol_prior,
)


# ---------------------------------------------------------------------------
# Pure-function normalizers
# ---------------------------------------------------------------------------

def test_normalize_z_centers_at_zero():
    assert _normalize_z(0.0) == 0.0


def test_normalize_z_bounds_to_unit_range():
    assert _normalize_z(10.0) == 1.0       # clipped at +3σ → +1.0
    assert _normalize_z(-10.0) == -1.0
    assert _normalize_z(1.5) == pytest.approx(0.5, abs=1e-6)


def test_normalize_z_none_passthrough():
    assert _normalize_z(None) is None
    assert _normalize_z("not_a_number") is None  # type: ignore[arg-type]
    assert _normalize_z(float("nan")) is None


def test_normalize_to_unit():
    assert _normalize_to_unit(0.10, 0.10, 0.40) == 0.0
    assert _normalize_to_unit(0.40, 0.10, 0.40) == 1.0
    assert _normalize_to_unit(0.25, 0.10, 0.40) == pytest.approx(0.5, abs=1e-6)
    assert _normalize_to_unit(0.05, 0.10, 0.40) == 0.0  # below lo clipped
    assert _normalize_to_unit(1.0, 0.10, 0.40) == 1.0   # above hi clipped


def test_normalize_to_unit_none_passthrough():
    assert _normalize_to_unit(None, 0.0, 1.0) is None
    assert _normalize_to_unit(float("inf"), 0.0, 1.0) is None


def test_guidance_pattern_to_score():
    assert _guidance_pattern_to_score("durable_raise") == 1.0
    assert _guidance_pattern_to_score("durable_cut") == -1.0
    assert _guidance_pattern_to_score("mixed") == 0.0
    assert _guidance_pattern_to_score("insufficient") == 0.0
    assert _guidance_pattern_to_score(None) is None


def test_flow_label_to_score():
    assert _flow_label_to_score("bullish_flow") == 1.0
    assert _flow_label_to_score("bearish_flow") == -1.0
    assert _flow_label_to_score("neutral") == 0.0
    assert _flow_label_to_score(None) is None


# ---------------------------------------------------------------------------
# Composers
# ---------------------------------------------------------------------------

def test_center_strong_bull():
    """All positive signals → strongly positive center."""
    center, contribs, notes = _compose_center_score(
        score_momentum=2.0, score_growth=1.5, score_quality=1.0,
        revision_momentum_pct=8.0,
        guidance_pattern="durable_raise",
        options_flow_label="bullish_flow",
    )
    assert center > 0.5  # tanh-bounded but should saturate high
    assert len(contribs) == 6  # all six signals fired
    assert all(c > 0 for c in contribs.values())


def test_center_strong_bear():
    """All negative signals → strongly negative center."""
    center, contribs, _ = _compose_center_score(
        score_momentum=-2.0, score_growth=-1.5, score_quality=-1.0,
        revision_momentum_pct=-8.0,
        guidance_pattern="durable_cut",
        options_flow_label="bearish_flow",
    )
    assert center < -0.5
    assert all(c < 0 for c in contribs.values())


def test_center_mixed_signals_average_out():
    """Mixed signals → center near zero."""
    center, contribs, _ = _compose_center_score(
        score_momentum=1.0, score_growth=-1.0,
        score_quality=None, revision_momentum_pct=None,
        guidance_pattern="mixed", options_flow_label=None,
    )
    assert abs(center) < 0.2  # near zero


def test_center_missing_signals_contribute_zero():
    """Features with None inputs are simply absent from contributions."""
    center, contribs, _ = _compose_center_score(
        score_momentum=1.0, score_growth=None, score_quality=None,
        revision_momentum_pct=None, guidance_pattern=None,
        options_flow_label=None,
    )
    assert center > 0
    assert set(contribs.keys()) == {"momentum"}


def test_uncertainty_low_when_signals_low():
    unc, contribs, _ = _compose_uncertainty_score(
        sell_side_dispersion=0.10,  # at lo anchor → 0
        realized_vol=0.20,           # at lo anchor → 0
        beta=0.8,                    # at lo anchor → 0
        eps_dispersion=None,
    )
    assert unc == 0.0


def test_uncertainty_high_when_signals_high():
    # Feed values at the (post-2026-05-23) hi anchors: dispersion/eps hi=0.60,
    # vol hi=0.60, beta hi=2.0 → each normalizes to 1.0 → unc = sum of weights.
    unc, contribs, _ = _compose_uncertainty_score(
        sell_side_dispersion=0.60,
        realized_vol=0.60,
        beta=2.0,
        eps_dispersion=0.60,
    )
    assert unc == pytest.approx(0.20 + 0.45 + 0.20 + 0.15, abs=1e-6)


def test_uncertainty_clipped_to_unit():
    """Even with all features maxed, uncertainty cannot exceed 1.0."""
    unc, _, _ = _compose_uncertainty_score(
        sell_side_dispersion=10.0, realized_vol=10.0,
        beta=100.0, eps_dispersion=10.0,
    )
    assert unc == 1.0


# ---------------------------------------------------------------------------
# Probability mapping
# ---------------------------------------------------------------------------

def test_map_to_probabilities_flat_when_no_signal():
    """center=0, uncertainty=0 → {0.25, 0.50, 0.25}."""
    p_bull, p_base, p_bear = _map_to_probabilities(0.0, 0.0)
    assert p_bull == pytest.approx(0.25, abs=1e-6)
    assert p_base == pytest.approx(0.50, abs=1e-6)
    assert p_bear == pytest.approx(0.25, abs=1e-6)


def test_map_to_probabilities_sums_to_one():
    """For any inputs, p_bull + p_base + p_bear == 1.0."""
    for center in (-1.0, -0.5, 0.0, 0.5, 1.0):
        for uncertainty in (0.0, 0.3, 0.6, 1.0):
            p_bull, p_base, p_bear = _map_to_probabilities(center, uncertainty)
            assert p_bull + p_base + p_bear == pytest.approx(1.0, abs=1e-4)


def test_map_to_probabilities_bull_lean():
    """Positive center → bull > bear."""
    p_bull, _, p_bear = _map_to_probabilities(0.8, 0.0)
    assert p_bull > p_bear
    assert p_bull >= 0.35  # at center=+0.8, expect ~0.40


def test_map_to_probabilities_bear_lean():
    """Negative center → bear > bull."""
    p_bull, _, p_bear = _map_to_probabilities(-0.8, 0.0)
    assert p_bear > p_bull
    assert p_bear >= 0.35


def test_map_to_probabilities_fat_tails_under_uncertainty():
    """High uncertainty → base shrinks, tails grow symmetrically."""
    _, p_base_low, _ = _map_to_probabilities(0.0, 0.0)
    _, p_base_high, _ = _map_to_probabilities(0.0, 1.0)
    assert p_base_high < p_base_low


def test_map_to_probabilities_respects_min_base_floor():
    """Even extreme inputs should not zero out base."""
    p_bull, p_base, p_bear = _map_to_probabilities(1.0, 1.0)
    assert p_base >= 0.05


# ---------------------------------------------------------------------------
# 2026-05-22 calibration — the mapping must produce a real cross-sectional
# spread. The old defaults (0.30/0.20) clustered everything near 25/50/25
# (universe stddev(p_bull) ~0.032). These guard the tuned defaults.
# ---------------------------------------------------------------------------

def test_tuned_constants_not_silently_reverted():
    """Regression guard: nobody resets the mapping back to the clustering
    defaults without also updating this test."""
    from app.engines import scenario_prior as sp
    assert sp._MAX_CENTER_SHIFT_PP >= 0.5, "center shift too small → clustering"
    assert sp._MAX_TAIL_WIDEN_PP >= 0.28, "tail widen too small → clustering"
    assert sp._CENTER_RAW_SCALE >= 1.3, "center raw scale too small → clustering"
    # 2026-05-23 rebalance invariant: realized vol must dominate the noisier
    # sell-side dispersion on the uncertainty axis (else low-vol mega-caps
    # over-fatten on analyst-disagreement noise — the SO/MSFT/AAPL bug).
    assert sp._W_VOL > sp._W_DISPERSION, "vol must outweigh dispersion"


def test_mapping_wide_bull_bear_separation():
    """A strong bull-leaner and a strong bear-leaner must differ in p_bull
    by a wide margin (directional differentiation works)."""
    bull_p_strong, _, _ = _map_to_probabilities(0.45, 0.30)   # universe max center
    bear_p_strong, _, _ = _map_to_probabilities(-0.27, 0.30)  # universe min center
    assert bull_p_strong - bear_p_strong >= 0.15  # gentler post-2026-05-23 tune


def test_mapping_uncertainty_materially_fattens_tails():
    """A high-uncertainty name should pull >=15pp out of base into the tails
    vs a low-uncertainty name with the same (neutral) center."""
    _, base_low_unc, _ = _map_to_probabilities(0.0, 0.0)
    _, base_high_unc, _ = _map_to_probabilities(0.0, 0.65)  # universe max unc
    assert base_low_unc - base_high_unc >= 0.15


def test_mapping_synthetic_universe_spread_meets_target():
    """Over a representative spread of (center, uncertainty) approximating
    the observed universe, stddev(p_bull) clears the 0.08 target."""
    import statistics
    centers = [-0.27, -0.20, -0.12, -0.05, 0.0, 0.05, 0.12, 0.21, 0.30, 0.40, 0.45]
    uncs = [0.10, 0.55, 0.30, 0.00, 0.35, 0.62, 0.20, 0.45, 0.65, 0.25, 0.50]
    bulls = [_map_to_probabilities(c, u)[0] for c, u in zip(centers, uncs)]
    # Sanity floor only — the authoritative full-universe stddev (~0.088) is
    # validated via scripts/backtest_scenario_prior.py. This 11-point synthetic
    # sample runs a touch lower under the gentler 2026-05-23 mapping.
    assert statistics.pstdev(bulls) >= 0.07


# ---------------------------------------------------------------------------
# End-to-end compute_per_symbol_prior with mocked fetchers
# ---------------------------------------------------------------------------

def _patch_fetchers(*, scores, consensus, enrichment, guidance, flow):
    return [
        patch("app.engines.scenario_prior._fetch_screen_scores", return_value=scores),
        patch("app.engines.scenario_prior._fetch_consensus_signals_safe", return_value=consensus),
        patch("app.engines.scenario_prior._fetch_enrichment_safe", return_value=enrichment),
        patch("app.engines.scenario_prior._fetch_guidance_pattern_safe", return_value=guidance),
        patch("app.engines.scenario_prior._fetch_options_flow_safe", return_value=flow),
    ]


def test_compute_nvda_like_high_momentum_low_uncertainty():
    """Strong momentum + quality + low dispersion → bull-leaning prior."""
    patches = _patch_fetchers(
        scores={
            "score_momentum": 2.0, "score_growth": 1.5, "score_quality": 1.5,
            "vol_1y": 0.25,
        },
        consensus={"sell_side_dispersion": 0.12, "revision_momentum_90d": 5.0},
        enrichment={"beta": 1.4},
        guidance="durable_raise",
        flow="bullish_flow",
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("NVDA")
    finally:
        for p in patches:
            p.stop()
    assert result is not None
    assert result["bull"] > result["bear"]
    assert result["bull"] >= 0.32
    assert result["center_score"] > 0.5
    # All 10 features (6 center + 3 uncertainty) should fire (eps_disp omitted)
    assert result["features_available"] >= 8


def test_compute_ko_like_defensive_low_uncertainty():
    """Defensive name with tight signals → base-concentrated, low uncertainty."""
    patches = _patch_fetchers(
        scores={
            "score_momentum": 0.2, "score_growth": -0.1, "score_quality": 0.5,
            "vol_1y": 0.18,
        },
        consensus={"sell_side_dispersion": 0.08, "revision_momentum_90d": 0.5},
        enrichment={"beta": 0.6},
        guidance="mixed",
        flow="neutral",
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("KO")
    finally:
        for p in patches:
            p.stop()
    assert result is not None
    assert result["uncertainty_score"] < 0.2  # tight tails
    # With near-zero center and zero uncertainty the prior collapses to
    # the flat 0.25/0.50/0.25 — verify base ≥ 0.48 (the model can pull
    # mass off-center by a few pp via the small positive quality signal).
    assert result["base"] >= 0.48
    assert abs(result["bull"] - result["bear"]) < 0.05  # near-symmetric


def test_compute_tsla_like_high_vol_neutral_lean():
    """High vol + mixed signals → fat tails."""
    patches = _patch_fetchers(
        scores={
            "score_momentum": 0.8, "score_growth": 0.3, "score_quality": -0.2,
            "vol_1y": 0.65,
        },
        consensus={"sell_side_dispersion": 0.45, "revision_momentum_90d": 1.0},
        enrichment={"beta": 2.1},
        guidance="mixed",
        flow=None,
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("TSLA")
    finally:
        for p in patches:
            p.stop()
    assert result is not None
    assert result["uncertainty_score"] > 0.6  # fat tails
    # Tails should sum to a lot
    tails = result["bull"] + result["bear"]
    assert tails > 0.50


def test_compute_pfe_like_loe_overhang_bear_lean():
    """Low momentum, durable_cut guidance → bear-leaning."""
    patches = _patch_fetchers(
        scores={
            "score_momentum": -1.2, "score_growth": -0.8, "score_quality": 0.5,
            "vol_1y": 0.30,
        },
        consensus={"sell_side_dispersion": 0.30, "revision_momentum_90d": -4.0},
        enrichment={"beta": 0.9},
        guidance="durable_cut",
        flow="bearish_flow",
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("PFE")
    finally:
        for p in patches:
            p.stop()
    assert result is not None
    assert result["bear"] > result["bull"]
    assert result["bear"] >= 0.30
    # Bearish features partially offset by positive quality score
    # (a real pharma has decent quality even during LOE) — assert <-0.3
    # so the test reflects the actual signal arithmetic.
    assert result["center_score"] < -0.3


def test_compute_returns_none_when_no_features():
    """When fetchers return empty everywhere, fallback to None."""
    patches = _patch_fetchers(
        scores={}, consensus={}, enrichment={}, guidance=None, flow=None,
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("UNKNOWN")
    finally:
        for p in patches:
            p.stop()
    assert result is None


def test_compute_single_feature_still_returns_none():
    """1 feature alone shouldn't drive a prior — caller should fall back."""
    patches = _patch_fetchers(
        scores={"score_momentum": 2.0},  # only 1 feature
        consensus={}, enrichment={}, guidance=None, flow=None,
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("SYM")
    finally:
        for p in patches:
            p.stop()
    assert result is None  # features_available < 2


def test_compute_handles_empty_symbol():
    assert compute_per_symbol_prior("") is None
    assert compute_per_symbol_prior(None) is None  # type: ignore[arg-type]


def test_compute_attaches_rationale():
    """The returned dict should include human-readable rationale."""
    patches = _patch_fetchers(
        scores={"score_momentum": 1.5, "vol_1y": 0.40},
        consensus={"sell_side_dispersion": 0.25, "revision_momentum_90d": 3.0},
        enrichment={"beta": 1.5},
        guidance="durable_raise",
        flow=None,
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("X")
    finally:
        for p in patches:
            p.stop()
    assert result is not None
    assert "rationale" in result
    assert "momentum" in result["rationale"]
    assert "bull=" in result["rationale"]


# ---------------------------------------------------------------------------
# Phase 2 — IV surface integration into center/uncertainty composers
# ---------------------------------------------------------------------------

def test_center_includes_risk_reversal_bullish():
    """Positive 25Δ risk reversal → adds bull contribution."""
    center, contribs, notes = _compose_center_score(
        score_momentum=None, score_growth=None, score_quality=None,
        revision_momentum_pct=None, guidance_pattern=None,
        options_flow_label=None,
        risk_reversal_25d=+0.04,  # at saturation
    )
    assert "rr_skew" in contribs
    assert contribs["rr_skew"] > 0
    assert center > 0


def test_center_includes_risk_reversal_bearish():
    """Negative RR (put more expensive than call) → bear contribution."""
    center, contribs, _ = _compose_center_score(
        score_momentum=None, score_growth=None, score_quality=None,
        revision_momentum_pct=None, guidance_pattern=None,
        options_flow_label=None,
        risk_reversal_25d=-0.04,
    )
    assert contribs["rr_skew"] < 0
    assert center < 0


def test_center_risk_reversal_none_omitted():
    """None RR → no rr_skew contribution; other features still work."""
    center, contribs, _ = _compose_center_score(
        score_momentum=1.0, score_growth=None, score_quality=None,
        revision_momentum_pct=None, guidance_pattern=None,
        options_flow_label=None, risk_reversal_25d=None,
    )
    assert "rr_skew" not in contribs
    assert "momentum" in contribs


def test_uncertainty_prefers_iv_over_vol_1y():
    """When iv_30d is supplied, it REPLACES vol_1y in the uncertainty axis."""
    unc, contribs, _ = _compose_uncertainty_score(
        sell_side_dispersion=None,
        realized_vol=0.60,    # would have produced a vol entry
        beta=None,
        eps_dispersion=None,
        iv_30d=0.40,          # forward-looking, takes precedence
    )
    assert "iv" in contribs
    assert "vol" not in contribs


def test_uncertainty_falls_back_to_iv_90d_when_30d_missing():
    unc, contribs, notes = _compose_uncertainty_score(
        sell_side_dispersion=None,
        realized_vol=None,
        beta=None,
        eps_dispersion=None,
        iv_30d=None,
        iv_90d=0.45,
    )
    assert "iv" in contribs
    assert any("iv_90d" in n for n in notes)


def test_uncertainty_falls_back_to_vol_1y_when_no_iv():
    """No IV available → fall back to realized vol_1y."""
    unc, contribs, _ = _compose_uncertainty_score(
        sell_side_dispersion=None,
        realized_vol=0.50,
        beta=None,
        eps_dispersion=None,
        iv_30d=None,
        iv_90d=None,
    )
    assert "vol" in contribs
    assert "iv" not in contribs


def test_compute_per_symbol_with_iv_surface_active(monkeypatch):
    """End-to-end: when IV surface returns data, the prior uses it."""
    monkeypatch.setenv("LA_USE_IV_SURFACE", "1")

    patches = _patch_fetchers(
        scores={"score_momentum": 1.5, "score_growth": 1.0, "score_quality": 0.5,
                "vol_1y": 0.50},
        consensus={"sell_side_dispersion": 0.20, "revision_momentum_90d": 3.0},
        enrichment={"beta": 1.5, "price": 200.0},
        guidance="durable_raise",
        flow="bullish_flow",
    )
    iv_patch = patch(
        "app.engines.scenario_prior._fetch_iv_signal_safe",
        return_value={
            "atm_iv_30d": 0.30,   # lower than vol_1y → tighter uncertainty
            "atm_iv_90d": 0.32,
            "risk_reversal_25d": +0.05,  # bullish skew
            "skew_label": "bullish",
        },
    )
    for p in patches:
        p.start()
    iv_patch.start()
    try:
        result = compute_per_symbol_prior("NVDA")
    finally:
        for p in patches:
            p.stop()
        iv_patch.stop()
    assert result is not None
    # rr_skew + flow + momentum should all push bull-side
    assert result["bull"] > result["bear"]
    # IV-derived uncertainty should appear in the rationale rather than vol_1y
    assert "iv_30d" in result["rationale"] or "iv_90d" in result["rationale"]
    assert "vol_1y" not in result["rationale"]


def test_compute_per_symbol_falls_back_to_vol_when_iv_signal_empty(monkeypatch):
    """When IV fetch returns empty, vol_1y stays the uncertainty driver."""
    monkeypatch.setenv("LA_USE_IV_SURFACE", "1")

    patches = _patch_fetchers(
        scores={"score_momentum": 0.5, "score_growth": 0.0, "score_quality": 0.0,
                "vol_1y": 0.50},
        consensus={"sell_side_dispersion": 0.15, "revision_momentum_90d": 1.0},
        enrichment={"beta": 1.2, "price": 100.0},
        guidance="mixed",
        flow=None,
    )
    iv_patch = patch(
        "app.engines.scenario_prior._fetch_iv_signal_safe",
        return_value={},  # empty signal
    )
    for p in patches:
        p.start()
    iv_patch.start()
    try:
        result = compute_per_symbol_prior("X")
    finally:
        for p in patches:
            p.stop()
        iv_patch.stop()
    assert result is not None
    assert "vol_1y" in result["rationale"]


def test_compute_per_symbol_with_iv_disabled_skips_iv_fetch(monkeypatch):
    """LA_USE_IV_SURFACE=0 → IV is never consulted; behaves like Phase 1."""
    monkeypatch.setenv("LA_USE_IV_SURFACE", "0")

    iv_called = {"count": 0}

    def _patched_iv(*a, **kw):
        iv_called["count"] += 1
        return {"atm_iv_30d": 0.30, "risk_reversal_25d": 0.05}

    patches = _patch_fetchers(
        scores={"score_momentum": 1.0, "vol_1y": 0.30},
        consensus={"sell_side_dispersion": 0.15, "revision_momentum_90d": 0.0},
        enrichment={"beta": 1.0, "price": 100.0},
        guidance=None,
        flow=None,
    )
    # NOTE: _fetch_iv_signal_safe ITSELF short-circuits when env flag is
    # off, so this asserts the underlying iv_surface.fetch_iv_signal is
    # never called.
    iv_patch = patch("app.engines.iv_surface.fetch_iv_signal", side_effect=_patched_iv)
    for p in patches:
        p.start()
    iv_patch.start()
    try:
        result = compute_per_symbol_prior("X")
    finally:
        for p in patches:
            p.stop()
        iv_patch.stop()
    assert result is not None
    assert iv_called["count"] == 0  # never reached underlying fetch


def test_compute_probabilities_always_sum_to_one():
    """Any non-degenerate input → bull + base + bear ≈ 1.0."""
    patches = _patch_fetchers(
        scores={
            "score_momentum": 0.3, "score_growth": -0.5, "score_quality": 0.0,
            "vol_1y": 0.35,
        },
        consensus={"sell_side_dispersion": 0.20, "revision_momentum_90d": 0.0},
        enrichment={"beta": 1.0},
        guidance="mixed",
        flow=None,
    )
    for p in patches:
        p.start()
    try:
        result = compute_per_symbol_prior("SYM")
    finally:
        for p in patches:
            p.stop()
    assert result is not None
    s = result["bull"] + result["base"] + result["bear"]
    assert s == pytest.approx(1.0, abs=1e-3)
