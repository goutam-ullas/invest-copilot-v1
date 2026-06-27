"""Tests for the Macro Desk scenario-tilt A/B validation harness.

The harness (`scripts/ab_validate_macro_tilt.py`) compares the tilted (post)
vs untilted (pre) scenario distributions stored on each verdict against the
realized outcome, scoring both with the same metric. These tests cover the
PURE scoring + aggregation layer (no DB) — they assert the scorer correctly
identifies which distribution was better-calibrated, that small-n prints an
ACCRUING read (not a verdict), and that nothing raises on missing data.

The script is under `scripts/`, not an installable package; load it by path.
"""
from __future__ import annotations

import importlib.util
import os

import pytest

# ── load the script module by path ─────────────────────────────────────────
_HERE = os.path.dirname(__file__)
_SCRIPT = os.path.normpath(os.path.join(_HERE, "..", "scripts", "ab_validate_macro_tilt.py"))
_spec = importlib.util.spec_from_file_location("ab_validate_macro_tilt", _SCRIPT)
abv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(abv)


TARGETS = {"bull": 120.0, "base": 100.0, "bear": 80.0}
PRE = {"bull": 0.30, "base": 0.50, "bear": 0.20}
POST_BULLISH = {"bull": 0.55, "base": 0.35, "bear": 0.10}


# ── realized_bucket ─────────────────────────────────────────────────────────

def test_realized_bucket_classification():
    assert abv.realized_bucket(122.0, 120.0, 100.0, 80.0) == "bull"
    assert abv.realized_bucket(120.0, 120.0, 100.0, 80.0) == "bull"  # boundary inclusive
    assert abv.realized_bucket(100.0, 120.0, 100.0, 80.0) == "base"
    assert abv.realized_bucket(79.0, 120.0, 100.0, 80.0) == "bear"
    assert abv.realized_bucket(80.0, 120.0, 100.0, 80.0) == "bear"  # boundary inclusive


def test_realized_bucket_unordered_targets():
    # bull/bear passed swapped — robust via max/min.
    assert abv.realized_bucket(122.0, 80.0, 100.0, 120.0) == "bull"
    assert abv.realized_bucket(70.0, 80.0, 100.0, 120.0) == "bear"


# ── brier / log-loss ────────────────────────────────────────────────────────

def test_brier_perfect_vs_wrong():
    perfect = {"bull": 1.0, "base": 0.0, "bear": 0.0}
    wrong = {"bull": 0.0, "base": 0.0, "bear": 1.0}
    assert abv.brier_score(perfect, "bull") == pytest.approx(0.0)
    assert abv.brier_score(wrong, "bull") == pytest.approx(2.0)


def test_log_loss_monotonic_in_assigned_prob():
    confident = {"bull": 0.9, "base": 0.05, "bear": 0.05}
    timid = {"bull": 0.4, "base": 0.3, "bear": 0.3}
    # higher prob on the realized bucket -> lower log-loss
    assert abv.log_loss(confident, "bull") < abv.log_loss(timid, "bull")


# ── score_pair: the core "which dist was better calibrated" identity ────────

def test_post_beats_pre_when_bull_happens():
    sc = abv.score_pair(PRE, POST_BULLISH, 122.0, TARGETS, "brier")
    assert sc is not None
    assert sc["bucket"] == "bull"
    # post puts more mass on bull -> lower (better) Brier
    assert sc["post_score"] < sc["pre_score"]


def test_post_loses_when_bear_happens():
    # SAME bull-heavy post dist; now bear is realized -> post should be WORSE.
    sc = abv.score_pair(PRE, POST_BULLISH, 78.0, TARGETS, "brier")
    assert sc is not None
    assert sc["bucket"] == "bear"
    assert sc["post_score"] > sc["pre_score"]


def test_ev_metric_picks_closer_expected_price():
    # realized = 100 (== base target). The dist whose EV is closer to 100 wins.
    sc = abv.score_pair(PRE, POST_BULLISH, 100.0, TARGETS, "ev")
    assert sc is not None
    assert "pre_ev" in sc and "post_ev" in sc
    closer_is_pre = abs(sc["pre_ev"] - 100.0) < abs(sc["post_ev"] - 100.0)
    wins_is_pre = sc["pre_score"] < sc["post_score"]
    assert closer_is_pre == wins_is_pre


# ── missing / degenerate data: never raises, returns None ───────────────────

def test_ev_without_targets_returns_none():
    assert abv.score_pair(PRE, POST_BULLISH, 100.0, None, "ev") is None


def test_brier_without_targets_returns_none():
    assert abv.score_pair(PRE, POST_BULLISH, 100.0, None, "brier") is None


def test_degenerate_distribution_returns_none():
    bad = {"bull": 0.0, "base": 0.0, "bear": 0.0}
    assert abv.score_pair(bad, POST_BULLISH, 100.0, TARGETS, "brier") is None


def test_missing_prob_key_returns_none():
    incomplete = {"bull": 0.5, "base": 0.5}  # no bear
    assert abv.score_pair(incomplete, POST_BULLISH, 100.0, TARGETS, "brier") is None


def test_unknown_metric_returns_none():
    assert abv.score_pair(PRE, POST_BULLISH, 122.0, TARGETS, "nonsense") is None


# ── normalization ───────────────────────────────────────────────────────────

def test_normalize_dist_renormalizes():
    d = abv._normalize_dist({"bull": 2.0, "base": 2.0, "bear": 0.0})
    assert d == pytest.approx({"bull": 0.5, "base": 0.5, "bear": 0.0})


def test_normalize_dist_rejects_non_dict_and_partial():
    assert abv._normalize_dist(None) is None
    assert abv._normalize_dist({"bull": 0.5}) is None


# ── aggregation: verdict at n>=min_n, ACCRUING below ────────────────────────

def _improving_set(n: int) -> list[dict]:
    # every item: bull realized, post bull-heavy -> post always wins
    return [abv.score_pair(PRE, POST_BULLISH, 122.0, TARGETS, "brier") for _ in range(n)]


def test_aggregate_improving_set_declares_improves():
    agg = abv.aggregate(_improving_set(25), "brier", min_n=20)
    assert agg["accruing"] is False
    assert "IMPROVES" in agg["headline"]
    assert agg["post_win_rate"] == 1.0
    assert agg["mean_post"] < agg["mean_pre"]


def test_aggregate_degrading_set_declares_degrades():
    # bear realized + bull-heavy post -> post always worse
    degrading = [abv.score_pair(PRE, POST_BULLISH, 78.0, TARGETS, "brier") for _ in range(25)]
    agg = abv.aggregate(degrading, "brier", min_n=20)
    assert agg["accruing"] is False
    assert "DEGRADES" in agg["headline"]
    assert agg["post_win_rate"] == 0.0


def test_aggregate_neutral_when_no_material_difference():
    # pre == post -> identical scores -> neutral band
    same = {"bull": 0.4, "base": 0.4, "bear": 0.2}
    scored = [abv.score_pair(same, same, 122.0, TARGETS, "brier") for _ in range(25)]
    agg = abv.aggregate(scored, "brier", min_n=20)
    assert agg["accruing"] is False
    assert "NEUTRAL" in agg["headline"]


def test_aggregate_small_n_is_accruing_not_a_verdict():
    agg = abv.aggregate(_improving_set(3), "brier", min_n=20)
    assert agg["accruing"] is True
    assert "ACCRUING" in agg["headline"]
    # crucially, no verdict word leaks at low n
    assert "IMPROVES" not in agg["headline"]
    assert "DEGRADES" not in agg["headline"]


def test_aggregate_empty_is_n_zero_accruing():
    agg = abv.aggregate([], "brier", min_n=20)
    assert agg["n"] == 0
    assert agg["accruing"] is True
    assert "ACCRUING" in agg["headline"]


# ── directional stats: immediate read even at low n ─────────────────────────

def test_directional_stats_counts_and_means():
    rows = [
        {"delta_bear_pp": 4.0, "sector": "Energy", "regime": "late_cycle: x"},
        {"delta_bear_pp": -2.0, "sector": "Technology", "regime": "late_cycle: x"},
        {"delta_bear_pp": 0.0, "sector": "Utilities", "regime": "expansion: y"},
        {"delta_bear_pp": None, "sector": None, "regime": None},  # skipped from deltas
    ]
    ds = abv.directional_stats(rows)
    assert ds["n_with_tilt"] == 4
    assert ds["n_bearish_tilt"] == 1
    assert ds["n_bullish_tilt"] == 1
    assert ds["n_flat"] == 1
    assert "Energy" in ds["by_sector"]
    assert ds["by_sector"]["Energy"]["mean_delta_bear_pp"] == pytest.approx(4.0)


def test_directional_stats_empty_never_raises():
    ds = abv.directional_stats([])
    assert ds["n_with_tilt"] == 0
    assert ds["mean_abs_delta_bear_pp"] == 0.0


# ── horizon resolution ──────────────────────────────────────────────────────

def test_resolve_horizon_uses_catalyst_then_default_then_clamps():
    assert abv._resolve_horizon_days(60, 90) == 60
    assert abv._resolve_horizon_days(None, 90) == 90
    assert abv._resolve_horizon_days(0, 90) == 90
    # clamps
    assert abv._resolve_horizon_days(5, 90) == abv._HORIZON_MIN_DAYS
    assert abv._resolve_horizon_days(9999, 90) == abv._HORIZON_MAX_DAYS


# ── _as_dict coercion (Postgres dict vs SQLite str) ─────────────────────────

def test_as_dict_handles_dict_str_and_garbage():
    assert abv._as_dict({"a": 1}) == {"a": 1}
    assert abv._as_dict('{"a": 1}') == {"a": 1}
    assert abv._as_dict("not json") is None
    assert abv._as_dict(None) is None
    assert abv._as_dict("[1,2,3]") is None  # list -> not a dict


# ── full self-test routine returns 0 ────────────────────────────────────────

def test_selftest_passes():
    assert abv._selftest() == 0
