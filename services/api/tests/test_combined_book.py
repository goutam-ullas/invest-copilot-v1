"""Combined-book pod aggregation (inverse-vol risk allocation + decorrelation) — pure analyze(), no DB.
See app/evals/combined_book.py."""
import math

from app.evals import combined_book as cb


def _series(vals):
    return {f"2025-{i+1:02d}-01": v for i, v in enumerate(vals)}


def test_sealed_is_equal_capital_and_inverse_vol_favors_low_vol():
    # pod A low vol, pod B high vol
    frs = {"A": _series([0.01, -0.01, 0.01, -0.01, 0.01, -0.01]),
           "B": _series([0.10, -0.10, 0.10, -0.10, 0.10, -0.10])}
    r = cb.analyze(frs, pods=["A", "B"])
    assert r["ok"], r
    assert r["sealed_scheme"] == "equal_capital", "the LIVE sealed book is equal-capital (Goodhart-clean)"
    eq = r["schemes"]["equal_capital"]["capital_weights"]
    assert abs(eq["A"] - 0.5) < 1e-9 and abs(eq["B"] - 0.5) < 1e-9, "equal capital = 1/N"
    iv = r["schemes"]["inverse_vol"]["capital_weights"]
    assert abs(sum(iv.values()) - 1.0) < 1e-6
    assert iv["A"] > iv["B"], "inverse-vol (illustrative) gives the low-vol pod more capital"


def test_decorrelation_ratio_below_one_for_anticorrelated_pods():
    # perfectly anti-correlated equal-vol pods -> combined vol << weighted-avg vol
    frs = {"A": _series([0.05, -0.05, 0.05, -0.05, 0.05, -0.05]),
           "B": _series([-0.05, 0.05, -0.05, 0.05, -0.05, 0.05])}
    r = cb.analyze(frs, pods=["A", "B"])
    assert r["ok"]
    eq = r["schemes"]["equal_capital"]
    assert eq["decorrelation_ratio"] is not None and eq["decorrelation_ratio"] < 1.0, \
        "anti-correlated pods diversify (combined vol < weighted-avg pod vol)"
    assert eq["ann_vol"] < max(r["pod_vol"].values())


def test_correlated_pods_no_diversification():
    # identical pods -> decorrelation ratio ~1 (no benefit) -> the honest 'need orthogonal types' message
    s = _series([0.03, -0.02, 0.04, -0.01, 0.02, -0.03])
    frs = {"A": s, "B": dict(s)}
    r = cb.analyze(frs, pods=["A", "B"])
    assert r["ok"]
    assert abs(r["schemes"]["equal_capital"]["decorrelation_ratio"] - 1.0) < 1e-6
    assert "orthogonal strategy" in r["decorrelation_note"]


def test_vol_target_leverage_computed():
    frs = {"A": _series([0.02, -0.01, 0.03, -0.02, 0.01, -0.02]),
           "B": _series([-0.01, 0.02, -0.02, 0.03, -0.01, 0.01])}
    r = cb.analyze(frs, pods=["A", "B"], vol_target=0.10)
    assert r["ok"]
    eq = r["schemes"]["equal_capital"]
    lev = eq["vol_target_leverage"]
    assert lev is not None and lev > 0
    assert abs(lev * eq["ann_vol"] - 0.10) < 1e-2  # leverage x combined vol ~= target vol


def test_needs_two_pods():
    assert cb.analyze({"A": _series([0.01, 0.02, 0.03, 0.04])}, pods=["A"])["ok"] is False
