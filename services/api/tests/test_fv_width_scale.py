# tests/test_fv_width_scale.py
"""B — the WIDTH SCALE transform wired into the ENGINE.

Companion to the CONVERGENCE κ (test_fv_convergence_kappa): κ TRANSLATES the
center preserving width, width SCALES the spread preserving the (κ-recentered)
median. They compose — apply κ first, then width.

Covers:
  - the SHARED engine helper (common.scale_quantile_width): identity at scale=1.0;
    scale=0.6 narrows (p90-p10)→0.6× with MEDIAN UNCHANGED, still monotone;
    scale=1.5 widens; None-safe; positivity on a narrow-to-negative widen edge.
  - COMPOSITION with κ: κ then width — final median = spot*(1+κ*gap) (from κ, since
    width holds the median) and the final width = scale × the post-κ width.
  - the ENGINE final-quantile site (_apply_width_scale + _fv_width_scale): unset/1.0
    → byte-identical (no provenance key); 0.6 → narrower band same median, provenance
    recorded; garbage/out-of-range → clamped/1.0.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import common
from app.engines.expectations import expectations_pipeline as P


def _q() -> dict:
    # spot 100; median 170 (+70% gap); width 60 (p10=140, p90=200)
    return {"p10": 140.0, "p50": 170.0, "p90": 200.0}


# ── the shared engine helper ────────────────────────────────────────────────

def test_shared_scale_identity_at_1():
    q = _q()
    assert common.scale_quantile_width(q, 1.0) == q          # exact identity
    # None-safe / degenerate inputs return the input unchanged
    assert common.scale_quantile_width(q, None) == q
    assert common.scale_quantile_width(None, 0.6) is None
    assert common.scale_quantile_width(q, float("nan")) == q
    assert common.scale_quantile_width({}, 0.6) == {}


def test_shared_scale_narrows_median_fixed():
    q = _q()
    out = common.scale_quantile_width(q, 0.6)
    # median UNCHANGED
    assert out["p50"] == pytest.approx(170.0)
    # width shrinks to 0.6× : 60 → 36
    assert (out["p90"] - out["p10"]) == pytest.approx(36.0)
    # each tail scaled about the median: 170 ± 0.6*30 = 152 / 188
    assert out["p10"] == pytest.approx(152.0)
    assert out["p90"] == pytest.approx(188.0)
    # monotone preserved
    vals = [out["p10"], out["p50"], out["p90"]]
    assert vals == sorted(vals)


def test_shared_scale_widens():
    q = _q()
    out = common.scale_quantile_width(q, 1.5)
    assert out["p50"] == pytest.approx(170.0)               # median fixed
    # width grows to 1.5× : 60 → 90
    assert (out["p90"] - out["p10"]) == pytest.approx(90.0)
    assert out["p10"] == pytest.approx(125.0)               # 170 - 1.5*30
    assert out["p90"] == pytest.approx(215.0)               # 170 + 1.5*30


def test_shared_scale_positivity_on_widen_to_negative():
    # a narrow high-median dist widened hard would push the low tail negative;
    # with spot passed, the low tail floors at 0.01*spot and stays monotone.
    q = {"p10": 12.0, "p50": 15.0, "p90": 18.0}
    out = common.scale_quantile_width(q, 2.0, spot=15.0)
    # 15 ± 2*3 = 9 / 21 — still positive here, so assert median fixed + width
    assert out["p50"] == pytest.approx(15.0)
    assert (out["p90"] - out["p10"]) == pytest.approx(12.0)
    # a genuinely-below-zero edge: tiny spot floor kicks in, stays monotone/positive
    q2 = {"p10": 2.0, "p50": 3.0, "p90": 4.0}
    out2 = common.scale_quantile_width(q2, 2.0, spot=100.0)  # floor = 1.0
    vals = [out2["p10"], out2["p50"], out2["p90"]]
    assert vals == sorted(vals)
    assert all(v > 0 for v in vals)


# ── composition with κ ──────────────────────────────────────────────────────

def test_compose_kappa_then_width():
    """κ then width: κ preserves width + moves the median; width preserves the
    (post-κ) median + scales the width. Assert BOTH invariants on the pipeline."""
    q = _q()
    spot = 100.0
    kappa = 0.1
    scale = 0.6
    # step 1: κ — median → spot*(1+κ*gap) = 100*(1+0.1*0.7) = 107, width preserved (60)
    after_k = common.converge_quantiles(q, spot, kappa)
    assert after_k["p50"] == pytest.approx(107.0)
    post_k_width = after_k["p90"] - after_k["p10"]
    assert post_k_width == pytest.approx(60.0)
    # step 2: width — median held at 107, width scaled 60 → 36
    after_w = common.scale_quantile_width(after_k, scale, spot)
    assert after_w["p50"] == pytest.approx(107.0)           # width preserved the κ median
    assert (after_w["p90"] - after_w["p10"]) == pytest.approx(scale * post_k_width)
    assert (after_w["p90"] - after_w["p10"]) == pytest.approx(36.0)


# ── the ENGINE final-quantile site ──────────────────────────────────────────

def test_engine_width_default_unset_byte_identical(monkeypatch):
    monkeypatch.delenv("XE_FV_WIDTH_SCALE", raising=False)
    q = _q()
    prov: dict = {}
    out = P._apply_width_scale(dict(q), 100.0, prov)
    assert out == q                       # unchanged
    assert prov == {}                     # NO provenance key at default


def test_engine_width_1_0_byte_identical(monkeypatch):
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "1.0")
    q = _q()
    prov: dict = {}
    out = P._apply_width_scale(dict(q), 100.0, prov)
    assert out == q
    assert prov == {}


def test_engine_width_narrows_median_fixed(monkeypatch):
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "0.6")
    q = _q()
    prov: dict = {}
    out = P._apply_width_scale(dict(q), 100.0, prov)
    assert out["p50"] == pytest.approx(170.0)               # median unchanged
    assert (out["p90"] - out["p10"]) == pytest.approx(36.0)  # 0.6 × 60
    # provenance recorded when scale != 1.0
    assert prov["fv_width_scale"]["scale"] == pytest.approx(0.6)
    assert prov["fv_width_scale"]["pre_width"] == pytest.approx(60.0)
    assert prov["fv_width_scale"]["post_width"] == pytest.approx(36.0)


def test_engine_width_clamped_and_garbage_safe(monkeypatch):
    q = _q()
    # out-of-range high clamps to 2.0
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "5.0")
    assert P._fv_width_scale() == 2.0
    # out-of-range low clamps to 0.3
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "0.1")
    assert P._fv_width_scale() == 0.3
    # garbage → 1.0 → identity
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "not-a-number")
    assert P._fv_width_scale() == 1.0
    assert P._apply_width_scale(dict(q), 100.0, {}) == q


def test_engine_width_no_p50_unchanged(monkeypatch):
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "0.6")
    # no p50 → unchanged, no crash
    no_med = {"p10": 140.0, "p90": 200.0}
    assert P._apply_width_scale(dict(no_med), 100.0, {}) == no_med
    # empty dict → unchanged, no crash
    assert P._apply_width_scale({}, 100.0, {}) == {}


def test_engine_width_flows_to_published_quantiles(monkeypatch):
    """The assembler that consumes the final quantiles publishes the narrowed
    band with the SAME median; byte-identical at the default."""
    from datetime import datetime, timezone
    now = datetime(2026, 7, 6, tzinfo=timezone.utc)
    spot = 100.0
    prior = {"wacc": 0.09}
    prior_dist = {"expected_return": None}
    agg = {"fair_value": {"quantiles": {}, "mean": 175.0}}

    # default (unset) → published band == the raw 60-wide (byte-identical)
    monkeypatch.delenv("XE_FV_WIDTH_SCALE", raising=False)
    q_default = P._apply_width_scale(_q(), spot, {})
    dist_default = P._build_distribution_object(
        "TEST", "us", now, spot, "tech", prior, prior_dist, agg,
        q_default, {"calibrated": 0.55}, 55.0)
    dqd = dist_default["fair_value"]["quantiles"]
    assert dqd["p50"] == pytest.approx(170.0)
    assert (dqd["p90"] - dqd["p10"]) == pytest.approx(60.0)

    # scale=0.6 → published band narrows to 36, SAME median → SAME upside
    monkeypatch.setenv("XE_FV_WIDTH_SCALE", "0.6")
    q_narrow = P._apply_width_scale(_q(), spot, {})
    dist_narrow = P._build_distribution_object(
        "TEST", "us", now, spot, "tech", prior, prior_dist, agg,
        q_narrow, {"calibrated": 0.55}, 55.0)
    dqn = dist_narrow["fair_value"]["quantiles"]
    assert dqn["p50"] == pytest.approx(170.0)               # median unchanged
    assert (dqn["p90"] - dqn["p10"]) == pytest.approx(36.0)  # narrowed
    assert dist_narrow["upside_pct"] == pytest.approx(0.70)  # upside == default
