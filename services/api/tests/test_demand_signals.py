"""Tests for the PIT demand-surprise signal (earnings_actuals)."""
from __future__ import annotations

from app.evals import demand_signals as ds


def _e(date, sp, ra, re_):
    from app.engines.expectations import common
    return {"date": common._to_dt(date), "eps_surprise_pct": sp,
            "rev_actual": ra, "rev_est": re_}


def test_asof_uses_only_reports_strictly_before_anchor():
    earnings = [_e("2023-11-01", 5.0, 110.0, 100.0),
                _e("2024-02-01", 2.0, 121.0, 110.0),  # after the anchor -> excluded
                _e("2023-08-01", -3.0, 95.0, 100.0)]
    # sort mimics load_earnings (ascending)
    earnings = sorted(earnings, key=lambda r: r["date"])
    f = ds.demand_features_asof(earnings, "2024-01-02")
    # latest visible report is 2023-11-01 (the Feb report is in the future)
    assert f["eps_surprise"] == 5.0
    assert abs(f["rev_surprise"] - 0.10) < 1e-9          # (110-100)/100
    # surprise_mom averages the two visible reports (-3 and +5)
    assert abs(f["surprise_mom"] - 1.0) < 1e-9


def test_asof_changes_as_anchor_moves():
    earnings = sorted([_e("2023-08-01", -3.0, 95.0, 100.0),
                       _e("2023-11-01", 5.0, 110.0, 100.0)],
                      key=lambda r: r["date"])
    early = ds.demand_features_asof(earnings, "2023-10-01")   # only Aug visible
    late = ds.demand_features_asof(earnings, "2024-01-02")    # Aug + Nov visible
    assert early["eps_surprise"] == -3.0
    assert late["eps_surprise"] == 5.0                        # moved with as_of


def test_no_past_reports_returns_none():
    earnings = [_e("2025-01-01", 5.0, 110.0, 100.0)]
    f = ds.demand_features_asof(earnings, "2024-01-02")
    assert all(v is None for v in f.values())


def test_rev_surprise_guards_zero_estimate():
    earnings = [_e("2023-11-01", 5.0, 110.0, 0.0)]
    f = ds.demand_features_asof(earnings, "2024-01-02")
    assert f["rev_surprise"] is None                          # no divide-by-zero


def test_feature_matrix_zscores_within_anchor():
    # three symbols, one anchor — z's should be finite and demeaned
    ctx = {(s, "2024-01-02"): {"spot": 100.0, "sector": "T"} for s in ("A", "B", "C")}

    class FakeConn:
        def execute(self, *a, **k):
            raise AssertionError("should use monkeypatched load_earnings")

    import app.evals.demand_signals as mod
    surprises = {"A": 8.0, "B": 0.0, "C": -8.0}

    def fake_load(conn, symbol):
        return sorted([_e("2023-11-01", surprises[symbol], 100.0 + surprises[symbol], 100.0)],
                      key=lambda r: r["date"])

    mod.load_earnings = fake_load  # type: ignore
    mx = mod.feature_matrix(FakeConn(), symbols=["A", "B", "C"],
                            anchors=["2024-01-02"], context=ctx)
    assert mx[("A", "2024-01-02")]["eps_surprise"] > 0
    assert mx[("C", "2024-01-02")]["eps_surprise"] < 0
