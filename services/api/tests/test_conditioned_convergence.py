"""Tests for the conditioned-convergence analysis (app/evals/conditioned_convergence.py).

Covers:
  * ridge_fit recovers a known linear relationship at alpha->0 and shrinks coefs
    as alpha grows;
  * rank_ic: +1 monotone-agree, -1 reversed, ~0 shuffled, None-safe;
  * standardize_within_anchor z-scores per anchor cohort (two anchors with
    different means both center to ~0);
  * run_conditioned_analysis POSITIVE control (realized truly = 0.1*gap +
    0.1*(gap*signal): B recovers k1>0 and beats A on test MSE) and NULL control
    (realized = 0.1*gap + pure noise on the interaction: B does NOT beat A).
"""
from __future__ import annotations

import numpy as np
import pytest

from app.evals.conditioned_convergence import (
    ridge_fit, rank_ic, standardize_within_anchor, run_conditioned_analysis,
)


# ---------------------------------------------------------------------------
# ridge_fit
# ---------------------------------------------------------------------------
def test_ridge_fit_recovers_linear_at_alpha_zero():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, 2))
    true_beta = np.array([2.0, -1.5])
    y = X @ true_beta  # exact linear, no noise, no intercept
    beta = ridge_fit(X, y, alpha=0.0)
    assert beta is not None
    assert np.allclose(beta, true_beta, atol=1e-6)


def test_ridge_fit_shrinks_coefs_as_alpha_grows():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(150, 2))
    true_beta = np.array([3.0, 2.0])
    y = X @ true_beta + rng.normal(scale=0.1, size=150)
    b0 = ridge_fit(X, y, alpha=0.0)
    b_small = ridge_fit(X, y, alpha=1.0)
    b_big = ridge_fit(X, y, alpha=1000.0)
    n0 = float(np.linalg.norm(b0))
    n_small = float(np.linalg.norm(b_small))
    n_big = float(np.linalg.norm(b_big))
    # monotone shrinkage of the coefficient-vector norm toward 0
    assert n_big < n_small < n0
    assert n_big < 0.5 * n0


def test_ridge_fit_none_safe():
    assert ridge_fit(np.empty((0, 2)), np.array([]), alpha=1.0) is None
    assert ridge_fit([[1.0]], [1.0, 2.0], alpha=1.0) is None  # y/X mismatch


# ---------------------------------------------------------------------------
# rank_ic
# ---------------------------------------------------------------------------
def test_rank_ic_monotone_agree_is_plus_one():
    pred = [1, 2, 3, 4, 5]
    realized = [10, 20, 30, 40, 50]
    assert rank_ic(pred, realized) == pytest.approx(1.0, abs=1e-9)


def test_rank_ic_reversed_is_minus_one():
    pred = [1, 2, 3, 4, 5]
    realized = [50, 40, 30, 20, 10]
    assert rank_ic(pred, realized) == pytest.approx(-1.0, abs=1e-9)


def test_rank_ic_shuffled_is_near_zero():
    rng = np.random.default_rng(42)
    n = 500
    pred = rng.normal(size=n)
    realized = rng.normal(size=n)  # independent
    ic = rank_ic(list(pred), list(realized))
    assert ic is not None
    assert abs(ic) < 0.15  # no systematic ordering


def test_rank_ic_none_safe():
    assert rank_ic([1.0], [2.0]) is None          # < 2 pairs
    assert rank_ic([1.0, None, 3.0], [1.0, 2.0, None]) is None  # only 1 valid pair
    assert rank_ic([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) is None    # constant series
    # monotone with one None pair dropped -> still +1 on the remaining
    assert rank_ic([1.0, 2.0, None, 4.0],
                   [10.0, 20.0, 30.0, 40.0]) == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------------------
# standardize_within_anchor
# ---------------------------------------------------------------------------
def test_standardize_within_anchor_per_cohort():
    # two anchors with DIFFERENT means; each should center to ~0 within itself.
    recs = [
        {"symbol": "A", "anchor": "2015-01-01", "sig": 10.0},
        {"symbol": "B", "anchor": "2015-01-01", "sig": 20.0},
        {"symbol": "C", "anchor": "2015-01-01", "sig": 30.0},
        {"symbol": "D", "anchor": "2020-01-01", "sig": 1000.0},
        {"symbol": "E", "anchor": "2020-01-01", "sig": 2000.0},
        {"symbol": "F", "anchor": "2020-01-01", "sig": 3000.0},
    ]
    out = standardize_within_anchor(recs, ["sig"])
    # per-anchor z-scores sum to ~0 within each cohort
    z_2015 = [r["sig_z"] for r in out if r["anchor"] == "2015-01-01"]
    z_2020 = [r["sig_z"] for r in out if r["anchor"] == "2020-01-01"]
    assert abs(sum(z_2015)) < 1e-9
    assert abs(sum(z_2020)) < 1e-9
    # the middle element of each cohort is the mean -> z == 0
    assert z_2015[1] == pytest.approx(0.0, abs=1e-9)
    assert z_2020[1] == pytest.approx(0.0, abs=1e-9)
    # both cohorts standardize to the SAME shape despite 100x different levels
    assert z_2015 == pytest.approx(z_2020, abs=1e-9)


def test_standardize_within_anchor_zero_std_and_missing():
    recs = [
        {"anchor": "2015-01-01", "sig": 5.0},   # single usable -> std 0 -> z 0
        {"anchor": "2016-01-01", "sig": 7.0},   # all-equal cohort -> z 0
        {"anchor": "2016-01-01", "sig": 7.0},
        {"anchor": "2016-01-01", "sig": None},  # missing -> z None
    ]
    out = standardize_within_anchor(recs, ["sig"])
    assert out[0]["sig_z"] == 0.0
    assert out[1]["sig_z"] == 0.0
    assert out[2]["sig_z"] == 0.0
    assert out[3]["sig_z"] is None


# ---------------------------------------------------------------------------
# run_conditioned_analysis — synthetic POSITIVE + NULL controls
# ---------------------------------------------------------------------------
def _synthetic_cache(true_interaction: bool, seed: int = 7) -> list[dict]:
    """Build a synthetic feature cache spanning train/val/test anchors.

    realized = 0.1*gap + (0.1*(gap*signal_raw)  if true_interaction
                          else pure noise unrelated to gap*signal).

    signal_raw is drawn per-record; gap is drawn positive-ish. Anchors span
    2013..2023 so all three folds populate under the default split
    (train<2018, 2018<=val<2021, test>=2021).
    """
    rng = np.random.default_rng(seed)
    anchors = [f"{yr}-01-02" for yr in range(2013, 2024)]
    recs: list[dict] = []
    for anchor in anchors:
        # ~40 names per anchor so cohorts are well-populated for z-scoring
        for i in range(40):
            gap = float(rng.uniform(-0.3, 0.6))
            sig = float(rng.normal())
            base = 0.1 * gap
            if true_interaction:
                signal_term = 0.1 * (gap * sig)
                noise = float(rng.normal(scale=0.01))
                realized = base + signal_term + noise
            else:
                # interaction carries NO information: realized depends only on
                # gap; the gap*sig term is pure noise wrt the outcome.
                noise = float(rng.normal(scale=0.05))
                realized = base + noise
            recs.append({
                "symbol": f"S{i}", "anchor": anchor, "region": "us",
                "gap": gap, "price_mom": sig,
                "earn_surprise_mom": None,
                "realized_365d": realized,
            })
    return recs


def test_positive_control_B_recovers_interaction_and_beats_A():
    recs = _synthetic_cache(true_interaction=True, seed=11)
    rep = run_conditioned_analysis(
        None, region="us", signals=["price_mom"],
        train_end="2018-01-01", val_end="2021-01-01",
        alphas=[0.0, 0.01, 0.1, 1.0, 10.0], records=recs)
    assert rep["ok"] is True
    a = rep["model_A"]
    b = rep["model_B"]
    # B recovers a POSITIVE interaction coefficient on gap*price_mom_z
    assert b["coefs"]["gap*price_mom_z"] > 0.0
    # B beats A out-of-sample on test MSE
    assert a["mse"] is not None and b["mse"] is not None
    assert b["mse"] < a["mse"]
    # and the headline flags the MSE win
    assert rep["headline"]["b_beats_a_mse"] is True


def test_null_control_no_material_win_across_seeds():
    """With NO true interaction, ridge + validation-selection must prevent a
    MATERIAL conditioned win. B = [gap, gap*sig_z] is a strict SUPERSET of A, so
    on pure noise ridge shrinks the interaction coef ~0 and B collapses to ~A —
    any OOS delta is 5th-decimal tie-noise. So the boolean `b_beats_a_both` is a
    coin-flip on a TIE and NOT a meaningful assertion (it flips ~40% of seeds).
    Assert on MAGNITUDE instead, across seeds: noise must not produce a MATERIAL
    win (real signals give a big margin — the positive control's ΔrankIC≈+0.29,
    not 5th-decimal). This is the true 'resists overfit' guarantee."""
    material = 0
    checked = 0
    for seed in range(30):
        recs = _synthetic_cache(true_interaction=False, seed=seed)
        rep = run_conditioned_analysis(
            None, region="us", signals=["price_mom"],
            train_end="2018-01-01", val_end="2021-01-01",
            alphas=[0.0, 0.01, 0.1, 1.0, 10.0, 100.0], records=recs)
        if not rep.get("ok"):
            continue
        checked += 1
        hl = rep["headline"]
        coef = abs((rep["model_B"]["coefs"] or {}).get("gap*price_mom_z", 0.0))
        dmse = hl.get("delta_mse") or 0.0          # B_mse - A_mse (<0 = B better)
        dric = hl.get("delta_rank_ic") or 0.0      # B_ric - A_ric (>0 = B better)
        # a MATERIAL win = a nonzero interaction coef AND a real (non-tie)
        # improvement on BOTH metrics — the shape a TRUE signal produces.
        if coef > 0.05 and dmse < -0.005 and dric > 0.03:
            material += 1
    assert checked >= 20
    # noise must not manufacture a material conditioned edge more than rarely.
    assert material <= 3, f"null control produced {material}/{checked} material wins"


def test_run_conditioned_analysis_empty_records():
    rep = run_conditioned_analysis(None, region="us", signals=["price_mom"],
                                   records=[])
    assert rep["ok"] is False
    assert rep["reason"] == "no_records"
