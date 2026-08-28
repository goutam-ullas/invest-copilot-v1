"""A five-year claim is not refuted by one quarterly miss.

The level trigger tested it as if it were: "revenue growth below 11.8% confirms
the bear case" fires on a single print against a claim about five years. The
proportionate test asks what a print does to the rate still required over the
REMAINING horizon, and whether that leaves the reference class.

The headroom is the readable part. Measured on real names, the raw threshold is
bimodal -- AVGO fires below +43% year-1 growth, MSFT only below -25.5% -- and
that is not two broken thresholds but one true statement about fragility said
badly. AVGO's path sits at its cohort's ceiling; MSFT's has 53pp of room.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import base_rate_engine as bre
from app.engines.expectations import scenario_cluster as sc


Q = {"p5": -0.02, "p25": 0.03, "p50": 0.07, "p75": 0.13, "p95": 0.24}


def test_inverse_quantile_round_trips():
    for p in (0.05, 0.25, 0.5, 0.75, 0.95):
        v = bre.value_at_percentile(p, Q)
        assert bre.percentile_of(v, Q) == pytest.approx(p, abs=1e-9)


def test_inverse_quantile_clamps_rather_than_inventing_a_tail():
    """A p99 request on a p5..p95 grid must return p95, not extrapolate. An
    invented tail would make the falsifier fire on a number no cohort produced."""
    assert bre.value_at_percentile(0.99, Q) == Q["p95"]
    assert bre.value_at_percentile(0.001, Q) == Q["p5"]


def test_inverse_quantile_is_monotone():
    vals = [bre.value_at_percentile(p / 100, Q) for p in range(1, 100)]
    assert vals == sorted(vals)


def test_no_quantiles_yields_none_not_zero():
    assert bre.value_at_percentile(0.95, None) is None
    assert bre.value_at_percentile(0.95, {}) is None
    assert bre.value_at_percentile(0.95, {"mean": 0.1}) is None


def _mk(monkeypatch, path, g_cap):
    class _Inv:
        @staticmethod
        def invert_expectations(*a, **k):
            return {"ok": True, "invertible": True, "required_path": path,
                    "cohort": {"cohort_key": "k"}}
    import sys
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _Inv)
    monkeypatch.setattr(bre, "driver_at_percentile", lambda *a, **k: g_cap)
    monkeypatch.setattr(sc, "_deadline", lambda *a, **k: "2027-01-01")


def _path(g1, rev0=100.0, g_rest=0.10):
    rows, rev = [], rev0
    for y in range(1, 6):
        g = g1 if y == 1 else g_rest
        rev *= (1.0 + g)
        rows.append({"year": y, "revenue": rev, "revenue_growth": g,
                     "ebitda_margin": 0.2})
    return rows


def test_a_path_far_under_the_cohort_ceiling_is_resilient(monkeypatch):
    """Required growth well below what the cohort can do: a single bad year is
    absorbed, so the trigger must NOT fire on an ordinary miss."""
    _mk(monkeypatch, _path(0.18), g_cap=0.35)
    f = sc._path_falsifier(object(), "TEST", "us", "2026-08-28T00:00:00+00:00", "base")
    assert f["headroom_pp"] > 10
    assert "resilient" in f["rationale"]
    assert f["threshold"] < 18.0


def test_a_path_at_the_cohort_ceiling_is_fragile(monkeypatch):
    """AVGO's real shape: the price already demands close to the most the
    reference class has produced, so the remainder goes out of reach on one
    ordinary print. That IS the finding, and it must be said."""
    _mk(monkeypatch, _path(0.46, g_rest=0.33), g_cap=0.34)
    f = sc._path_falsifier(object(), "TEST", "us", "2026-08-28T00:00:00+00:00", "base")
    assert f["headroom_pp"] <= 10
    assert "fragile" in f["rationale"].lower()


def test_headroom_is_the_gap_between_what_is_asked_and_what_is_survivable(monkeypatch):
    _mk(monkeypatch, _path(0.18), g_cap=0.35)
    f = sc._path_falsifier(object(), "TEST", "us", "2026-08-28T00:00:00+00:00", "base")
    assert f["headroom_pp"] == pytest.approx(
        f["required_growth_y1"] * 100 - f["threshold"], abs=0.15)


def test_revenue_reads_at_a_human_magnitude():
    """`_usd` is for per-share prices; on a revenue line it printed
    '$296,196,063,117', which nobody reads as $296bn."""
    assert sc._usd_scale(296_196_063_117) == "$296bn"
    assert sc._usd_scale(1_333_872_502_947) == "$1.33tn"
    assert sc._usd_scale(None) == "n/a"


def test_no_cohort_cap_yields_no_falsifier_rather_than_a_guess(monkeypatch):
    _mk(monkeypatch, _path(0.18), g_cap=None)
    assert sc._path_falsifier(object(), "T", "us", "2026-08-28", "base") is None
