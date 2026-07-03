# tests/test_forecast_aggregator.py
"""PR-3.4 — the seat AGGREGATOR math (forecast_aggregator).

Asserts the four load-bearing mechanisms as pure math (no DB, no LLM):

  1. skill-weight SHRINKS TO EQUAL below n=30 resolved outcomes; above it,
     high-skill seats weigh more.
  2. MAUBOUSSIN SHRINKAGE direction: posterior = prior + r_direct×(shifted−prior)
     — growth (r≈0) barely moves; margin (r high) moves most of the way.
  3. DISPERSION widens the posterior VARIANCE, never the mean.
  4. VINCENTIZED quantile averaging of the seat fundamental paths.
"""
from __future__ import annotations

from app.engines.expectations import forecast_aggregator as A


def _prior():
    return {
        "ok": True, "invertible": True, "symbol": "T", "sector": "Technology",
        "cohort_key": "Technology|d5|q4", "spot": 100.0, "wacc": 0.09,
        "ctx": {"rev0": 1000, "margin_start": 0.30, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": 0.0, "shares": 100, "wacc": 0.09,
                "g_term": 0.025, "midyear": True, "spot": 100.0},
        "params": {
            "growth_y1": {"mean": 0.10, "sd": 0.05},
            "growth_2_5": {"mean": 0.07, "sd": 0.06, "r_direct": 0.05},
            "margin": {"mstar_mean": 0.30, "mstar_sd": 0.04,
                       "op_leverage_beta": 0.2, "ramp_years": 5.0},
            "terminal": {"g_mean": 0.025, "g_sd": 0.004, "cap": 0.042,
                         "exit_multiple": 14.0, "exit_multiple_sd": 0.18,
                         "is_high_growth": False},
            "wacc": {"base": 0.09, "erp": 0.055, "beta": 1.1, "rf": 0.042,
                     "size_premium": 0.0},
        },
        "glide": {"target": 0.025},
        "rerating": {"current_multiple": 5.0, "own_through_cycle_multiple": 6.0,
                     "n_years": 6},
        "carry": {"shareholder_yield": 0.02},
        "_detail": {"growth_2_5": {"cohort_level": "sector_size", "n": 120},
                    "margin": {"persistence_r": 0.8}},
        "no_cohort": False,
    }


# ── 1. skill-weight shrinks to equal below n=30 ─────────────────────────────

def test_skill_weight_equal_below_n30():
    skill = {"s1": {"skill": 0.9, "n_resolved": 5},
             "s2": {"skill": 0.5, "n_resolved": 5}}
    w1 = A._seat_weight("s1", skill, 30)
    w2 = A._seat_weight("s2", skill, 30)
    assert w1 == 1.0 and w2 == 1.0  # below n=30 → equal


def test_skill_weight_differentiated_above_n30():
    skill = {"s1": {"skill": 0.9, "n_resolved": 50},
             "s2": {"skill": 0.4, "n_resolved": 50}}
    w1 = A._seat_weight("s1", skill, 30)
    w2 = A._seat_weight("s2", skill, 30)
    assert w1 > w2  # high-skill seat weighs more when mature
    assert w2 >= 0.25  # a below-naive seat still votes (never 0)


def test_no_skill_cell_defaults_equal():
    assert A._seat_weight("unknown", {}, 30) == 1.0


# ── 2. Mauboussin shrinkage direction ───────────────────────────────────────

def test_mauboussin_growth_r0_barely_moves_mean():
    """Growth r=0 → the seat notch can't move the base rate (posterior≈prior)."""
    stat = {"mean": 0.10, "sd": 0.06, "r_direct": 0.0}
    res = A._combine_driver("growth_2_5", [("a", 2), ("b", 2), ("c", 2)],
                            stat, {}, 30)
    assert abs(res["posterior_mean"] - 0.10) < 1e-9
    # but the "shifted" value DID move (the evidence is recorded, just shrunk away)
    assert res["shifted"] > 0.10


def test_mauboussin_margin_high_r_moves_toward_shifted():
    """Margin r=0.8 → posterior moves most of the way to the shifted value."""
    stat = {"mean": 0.20, "sd": 0.05, "r_direct": 0.8}
    res = A._combine_driver("margin", [("a", 2), ("b", 2), ("c", 2)], stat, {}, 30)
    shift = 2 * 0.25 * 0.05  # median_notch × 0.25σ × prior_sd
    expected = 0.20 + 0.8 * shift
    assert abs(res["posterior_mean"] - expected) < 1e-6


def test_no_notches_posterior_equals_prior():
    stat = {"mean": 0.12, "sd": 0.05, "r_direct": 0.5}
    res = A._combine_driver("growth_2_5", [], stat, {}, 30)
    assert res["posterior_mean"] == 0.12
    assert res["sd"] == 0.05
    assert res["n_seats"] == 0


# ── 3. dispersion widens variance NOT mean ──────────────────────────────────

def test_dispersion_widens_variance_not_mean():
    stat = {"mean": 0.10, "sd": 0.06, "r_direct": 0.5}
    # disagreeing seats with a weighted median ≈ 0 (spread but centered)
    disagree = A._combine_driver("growth_2_5",
                                 [("a", -2), ("b", 2), ("c", 1), ("d", -1)],
                                 stat, {}, 30)
    tight = A._combine_driver("growth_2_5",
                              [("a", 1), ("b", 1), ("c", 1)], stat, {}, 30)
    # wider disagreement → wider sd
    assert disagree["sd"] > tight["sd"]
    # the disagreeing set's mean is NOT pushed by the spread (median≈0 → near prior)
    assert abs(disagree["posterior_mean"] - 0.10) < 0.02


def test_tight_consensus_no_extra_widening():
    stat = {"mean": 0.10, "sd": 0.06, "r_direct": 0.5}
    res = A._combine_driver("growth_2_5", [("a", 1), ("b", 1), ("c", 1)],
                            stat, {}, 30)
    # all-agree → IQR 0 → sd stays at the prior floor
    assert res["notch_iqr"] == 0.0
    assert abs(res["sd"] - 0.06) < 1e-9


# ── 4. Vincentized fundamental-path combine ─────────────────────────────────

def test_vincentize_averages_quantiles():
    seats = [
        {"abstained": False, "fundamental_path": [
            {"q": 1, "p10": 0.05, "p50": 0.10, "p90": 0.15},
            {"q": 2, "p10": 0.04, "p50": 0.09, "p90": 0.14}]},
        {"abstained": False, "fundamental_path": [
            {"q": 1, "p10": 0.07, "p50": 0.12, "p90": 0.17}]},
    ]
    vp = A.vincentize_fundamental_paths(seats)
    q1 = next(e for e in vp if e["q"] == 1)
    assert abs(q1["p50"] - 0.11) < 1e-9   # mean(0.10, 0.12)
    assert abs(q1["p10"] - 0.06) < 1e-9   # mean(0.05, 0.07)
    assert q1["n"] == 2
    q2 = next(e for e in vp if e["q"] == 2)
    assert q2["n"] == 1  # only one seat had q2


def test_vincentize_skips_abstained_seats():
    seats = [
        {"abstained": True, "fundamental_path": [{"q": 1, "p50": 0.99}]},
        {"abstained": False, "fundamental_path": [{"q": 1, "p50": 0.10}]},
    ]
    vp = A.vincentize_fundamental_paths(seats)
    assert vp[0]["p50"] == 0.10  # abstained seat's 0.99 ignored


def test_vincentize_empty():
    assert A.vincentize_fundamental_paths([]) == []


# ── weighted median / IQR primitives ────────────────────────────────────────

def test_weighted_median_respects_weights():
    # heavy weight on the low value pulls the median down
    m = A._weighted_median([1.0, 5.0], [10.0, 1.0])
    assert m == 1.0


def test_weighted_iqr_zero_for_single():
    assert A._weighted_iqr([3.0], [1.0]) == 0.0


# ── end-to-end aggregate() through the MC DCF kernel ────────────────────────

def test_aggregate_end_to_end_distribution():
    prior = _prior()
    seats = [
        {"seat_id": "seat_sonnet_persistence", "seat_kind": "llm",
         "abstained": False,
         "notches": [{"driver": "growth_2_5", "delta_sigma": 2,
                      "direction": "up", "cited_claim_ids": ["c1"]}],
         "p_exceed": {"growth_2_5": 0.62},
         "fundamental_path": [{"q": 1, "p10": 0.05, "p50": 0.10, "p90": 0.15}]},
        {"seat_id": "seat_naive", "seat_kind": "deterministic",
         "abstained": False, "notches": [],
         "p_exceed": {"growth_y1": 0.50, "growth_2_5": 0.50}},
    ]
    res = A.aggregate("T", "us", prior, seats, conn=None)
    assert res["ok"] and res["invertible"]
    q = res["fair_value"]["quantiles"]
    assert q["p10"] < q["p50"] < q["p90"]
    assert res["n_seats_used"] == 2
    assert "growth_2_5" in res["posteriors"]


def test_aggregate_passes_through_non_invertible_prior():
    res = A.aggregate("JPM", "us", {"ok": True, "invertible": False,
                                    "reason": "sector_not_fcf_invertible"},
                      [], conn=None)
    assert res["invertible"] is False
    assert "sector_not_fcf_invertible" in res["reason"]


def test_combine_p_exceed_preserves_zero_vote():
    """A driver p_exceed of exactly 0.0 (all seats bearish) must survive the
    combine — it is the strongest bearish signal, not a missing value."""
    seats = [
        {"seat_id": "s1", "abstained": False, "notches": [],
         "p_exceed": {"growth_y1": 0.0}},
        {"seat_id": "s2", "abstained": False, "notches": [],
         "p_exceed": {"growth_y1": 0.0}},
    ]
    out = A._combine_p_exceed(seats, {}, 30)
    assert out["growth_y1"] == 0.0


# ── weight-cap renormalization (the 0.35-of-FINAL-total invariant) ──────────

def test_cap_and_renormalize_final_share_respected():
    w = A._cap_and_renormalize([10.0, 1.0, 1.0, 1.0], 0.35)
    total = sum(w)
    assert max(w) <= 0.35 * total + 1e-9


def test_cap_and_renormalize_equal_when_cap_unreachable():
    # 2 seats, cap 0.35 → 0.70 < 1 → no seat can sit under 0.35 → converge EQUAL
    w = A._cap_and_renormalize([9.0, 1.0], 0.35)
    assert w[0] == w[1]


def test_dominant_seat_capped_in_combine_driver():
    """A high-skill mature seat can't dominate the median: its FINAL weight is
    capped at 0.35 of the final total, so three opposing seats carry it."""
    skill = {"dom": {"skill": 1.0, "n_resolved": 100},
             "a": {"skill": 0.5, "n_resolved": 100},
             "b": {"skill": 0.5, "n_resolved": 100},
             "c": {"skill": 0.5, "n_resolved": 100}}
    notches = [("dom", 4), ("a", -1), ("b", -1), ("c", -1)]
    res = A._combine_driver("growth_2_5", notches,
                            {"mean": 0.1, "sd": 0.06, "r_direct": 0.5}, skill, 30)
    assert res["median_notch"] < 0  # capped dominant seat can't flip the median


def test_p_exceed_uses_same_dominance_cap():
    skill = {"dom": {"skill": 1.0, "n_resolved": 100},
             "a": {"skill": 0.5, "n_resolved": 100},
             "b": {"skill": 0.5, "n_resolved": 100},
             "c": {"skill": 0.5, "n_resolved": 100}}
    seats = [
        {"seat_id": "dom", "abstained": False, "p_exceed": {"growth_y1": 1.0}},
        {"seat_id": "a", "abstained": False, "p_exceed": {"growth_y1": 0.0}},
        {"seat_id": "b", "abstained": False, "p_exceed": {"growth_y1": 0.0}},
        {"seat_id": "c", "abstained": False, "p_exceed": {"growth_y1": 0.0}},
    ]
    out = A._combine_p_exceed(seats, skill, 30)
    # capped dom weight ≤ 0.35 of total → its 1.0 vote can't run the mean up
    assert out["growth_y1"] <= 0.42
