# tests/test_fv_gap_cap.py
"""Roadmap D interim — the per-name GAP CAP wired into the ENGINE.

The deterministic spine has rank-IC≈0 (calibrates the aggregate, does NOT rank
names), so its per-NAME fair-value EXTREMES are noise. The aggregate is already
unbiased, so we must NOT shrink every name (that is what κ does). The gap cap is
a per-name ADAPTIVE κ: for a name with implied gap g = p50/spot-1, if |g|>cap then
κ_eff = cap/|g| (in (0,1)) else 1.0 (identity). It reuses the PROVEN
converge_quantiles TRANSLATE, touching ONLY extreme names, leaving moderate names
BYTE-IDENTICAL. ALL ship-dark: XE_FV_GAP_CAP unset/"0" = DISABLED.

Covers:
  - _fv_gap_cap knob parsing (disabled defaults + clamps).
  - _apply_gap_cap: disabled → byte-identical; moderate untouched; extreme
    clamped (pos + neg) with width preserved + provenance; None/no-p50/bad-spot
    safe.
  - COMPOSES: cap then width (cap clamps the median, width scales the spread
    around the CAPPED median).
"""
from __future__ import annotations

import pytest

from app.engines.expectations import expectations_pipeline as P


# ── the knob ─────────────────────────────────────────────────────────────────

def test_fv_gap_cap_disabled_defaults(monkeypatch):
    monkeypatch.delenv("XE_FV_GAP_CAP", raising=False)
    assert P._fv_gap_cap() == 0.0          # unset → disabled
    monkeypatch.setenv("XE_FV_GAP_CAP", "0")
    assert P._fv_gap_cap() == 0.0
    monkeypatch.setenv("XE_FV_GAP_CAP", "")
    assert P._fv_gap_cap() == 0.0          # blank → disabled
    monkeypatch.setenv("XE_FV_GAP_CAP", "not-a-number")
    assert P._fv_gap_cap() == 0.0          # garbage → disabled
    monkeypatch.setenv("XE_FV_GAP_CAP", "-1.0")
    assert P._fv_gap_cap() == 0.0          # negative → disabled


def test_fv_gap_cap_parses_and_clamps(monkeypatch):
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.6")
    assert P._fv_gap_cap() == pytest.approx(0.6)
    monkeypatch.setenv("XE_FV_GAP_CAP", "5.0")
    assert P._fv_gap_cap() == pytest.approx(3.0)     # clamps high to 3.0
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.02")
    assert P._fv_gap_cap() == pytest.approx(0.10)    # clamps low to 0.10


# ── the transform ────────────────────────────────────────────────────────────

def _bullish_q() -> dict:
    # spot 100, median 170 → gap +70%
    return {"p10": 140.0, "p50": 170.0, "p90": 200.0}


def test_gap_cap_disabled_byte_identical(monkeypatch):
    monkeypatch.delenv("XE_FV_GAP_CAP", raising=False)
    q = _bullish_q()
    prov: dict = {}
    out = P._apply_gap_cap(dict(q), 100.0, prov)
    assert out == q                        # byte-identical
    assert prov == {}                      # NO provenance at default


def test_gap_cap_moderate_untouched(monkeypatch):
    # cap 0.60, spot 100, p50 150 → gap +0.50 <= 0.60 → untouched
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.60")
    q = {"p10": 120.0, "p50": 150.0, "p90": 180.0}
    prov: dict = {}
    out = P._apply_gap_cap(dict(q), 100.0, prov)
    assert out == q                        # BYTE-IDENTICAL
    assert prov == {}                      # NO provenance


def test_gap_cap_extreme_positive_clamped(monkeypatch):
    # cap 0.60, spot 100, p50 170 → gap +0.70 > 0.60 → clamp
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.60")
    q = _bullish_q()
    spot = 100.0
    prov: dict = {}
    out = P._apply_gap_cap(dict(q), spot, prov)
    # capped median = spot*(1+0.60) = 160
    assert out["p50"] == pytest.approx(160.0)
    assert (out["p50"] / spot - 1.0) == pytest.approx(0.60)
    # width preserved (uniform TRANSLATE)
    assert (out["p90"] - out["p10"]) == pytest.approx(q["p90"] - q["p10"])
    # provenance recorded, κ_eff = cap/|g| = 0.6/0.7
    gc = prov["fv_gap_cap"]
    assert gc["cap"] == pytest.approx(0.60)
    assert gc["pre_gap"] == pytest.approx(0.70)
    assert gc["post_gap"] == pytest.approx(0.60)
    assert gc["kappa_eff"] == pytest.approx(0.6 / 0.7, abs=1e-4)


def test_gap_cap_extreme_negative_clamped(monkeypatch):
    # cap 0.50, spot 100, p50 30 → gap -0.70 → clamp to -0.50 → 50
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.50")
    q = {"p10": 10.0, "p50": 30.0, "p90": 60.0}
    spot = 100.0
    prov: dict = {}
    out = P._apply_gap_cap(dict(q), spot, prov)
    assert out["p50"] == pytest.approx(50.0)      # spot*(1-0.50)
    # width preserved
    assert (out["p90"] - out["p10"]) == pytest.approx(q["p90"] - q["p10"])
    # monotone + positive
    vals = [out["p10"], out["p50"], out["p90"]]
    assert vals == sorted(vals)
    assert all(v > 0 for v in vals)
    assert prov["fv_gap_cap"]["kappa_eff"] == pytest.approx(0.5 / 0.7, abs=1e-4)


def test_gap_cap_none_no_p50_bad_spot_safe(monkeypatch):
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.60")
    q = _bullish_q()
    # no p50 → unchanged, no crash
    no_med = {"p10": 140.0, "p90": 200.0}
    assert P._apply_gap_cap(dict(no_med), 100.0, {}) == no_med
    # spot <= 0 / None → unchanged
    assert P._apply_gap_cap(dict(q), 0.0, {}) == q
    assert P._apply_gap_cap(dict(q), None, {}) == q
    # empty dict → unchanged
    assert P._apply_gap_cap({}, 100.0, {}) == {}


# ── COMPOSES: cap then width ─────────────────────────────────────────────────

def test_compose_gap_cap_then_width(monkeypatch):
    """cap clamps the median, THEN width scales the spread around the CAPPED
    median (final median == capped median; width == scale × post-cap width)."""
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.60")
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "0.5")
    q = _bullish_q()
    spot = 100.0

    capped = P._apply_gap_cap(dict(q), spot, {})
    assert capped["p50"] == pytest.approx(160.0)     # capped median
    post_cap_width = capped["p90"] - capped["p10"]   # preserved 60.0
    assert post_cap_width == pytest.approx(60.0)

    scaled = P._apply_width_scale(dict(capped), spot, {})
    # width scales around the CAPPED median: median unchanged
    assert scaled["p50"] == pytest.approx(160.0)
    # spread halved
    assert (scaled["p90"] - scaled["p10"]) == pytest.approx(0.5 * post_cap_width)


def test_compose_order_cap_precedes_width_via_build(monkeypatch):
    """End-to-end at the assembler: cap then width publishes the capped median
    with a scaled spread."""
    from datetime import datetime, timezone
    monkeypatch.setenv("XE_FV_GAP_CAP", "0.60")
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "0.5")
    now = datetime(2026, 7, 6, tzinfo=timezone.utc)
    spot = 100.0
    prior = {"wacc": 0.09}
    prior_dist = {"expected_return": None}
    agg = {"fair_value": {"quantiles": {}, "mean": 175.0}}

    q = P._apply_gap_cap(_bullish_q(), spot, {})
    q = P._apply_width_scale(q, spot, {})
    dist = P._build_distribution_object(
        "TEST", "us", now, spot, "tech", prior, prior_dist, agg,
        q, {"calibrated": 0.55}, 55.0)
    dq = dist["fair_value"]["quantiles"]
    assert dq["p50"] == pytest.approx(160.0)         # capped median published
    assert dist["upside_pct"] == pytest.approx(0.60)
    assert (dq["p90"] - dq["p10"]) == pytest.approx(30.0)  # 0.5 × 60


def test_engine_gap_cap_default_byte_identical_in_build(monkeypatch):
    """Default (unset) → the published quantiles are byte-identical."""
    from datetime import datetime, timezone
    monkeypatch.delenv("XE_FV_GAP_CAP", raising=False)
    now = datetime(2026, 7, 6, tzinfo=timezone.utc)
    spot = 100.0
    prior = {"wacc": 0.09}
    prior_dist = {"expected_return": None}
    agg = {"fair_value": {"quantiles": {}, "mean": 175.0}}

    q = P._apply_gap_cap(_bullish_q(), spot, {})
    dist = P._build_distribution_object(
        "TEST", "us", now, spot, "tech", prior, prior_dist, agg,
        q, {"calibrated": 0.55}, 55.0)
    assert dist["fair_value"]["quantiles"]["p50"] == pytest.approx(170.0)
    assert dist["upside_pct"] == pytest.approx(0.70)
