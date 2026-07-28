"""Concentration-floored mean-variance weights — the allocator fix for score-proportional equity dilution.

See app/evals/combined_book.py::meanvar_floored_weights. Pure weight logic (monkeypatched net series, no DB).
"""
import app.evals.combined_book as cb
from app.evals.combined_book import meanvar_floored_weights, EQUITY_FLOOR


def _seed(monkeypatch, series_by_bt):
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: series_by_bt.get(bt, {}))


def _flat(mean, n=40, start=2015):
    # a deterministic monthly series with a given mean and small fixed vol -> stable PIT mean/var
    out = {}
    for i in range(n):
        y, m = start + i // 12, i % 12 + 1
        out[f"{y}-{m:02d}"] = mean + (0.001 if i % 2 else -0.001)
    return out


def test_equity_leg_pinned_at_floor(monkeypatch):
    specs = [("x", "qv_factor"), ("x", "carry_curve"), ("x", "fx_carry")]
    _seed(monkeypatch, {"qv_factor": _flat(0.02), "carry_curve": _flat(0.004), "fx_carry": _flat(0.006)})
    w, diag = meanvar_floored_weights(specs, "2020-01")
    assert abs(w[("x", "qv_factor")] - EQUITY_FLOOR) < 1e-9          # equity pinned exactly at the floor
    assert abs(sum(w.values()) - 1.0) < 1e-9                          # weights sum to 1
    non_eq = sum(v for k, v in w.items() if k[1] != "qv_factor")
    assert abs(non_eq - (1.0 - EQUITY_FLOOR)) < 1e-9                  # the rest shares (1-floor)


def test_higher_score_pod_gets_more_of_the_sleeve(monkeypatch):
    specs = [("x", "qv_factor"), ("x", "carry_curve"), ("x", "fx_carry")]
    # fx has the higher mean/var -> should take more of the non-equity sleeve than carry
    _seed(monkeypatch, {"qv_factor": _flat(0.02), "carry_curve": _flat(0.003), "fx_carry": _flat(0.010)})
    w, _ = meanvar_floored_weights(specs, "2020-01")
    assert w[("x", "fx_carry")] > w[("x", "carry_curve")]


def test_falls_back_to_plain_meanvar_without_equity_leg(monkeypatch):
    specs = [("x", "carry_curve"), ("x", "fx_carry")]
    _seed(monkeypatch, {"carry_curve": _flat(0.004), "fx_carry": _flat(0.006)})
    w, diag = meanvar_floored_weights(specs, "2020-01")
    assert abs(sum(w.values()) - 1.0) < 1e-9
    assert diag.get("scheme") != "meanvar_floored"                   # used the plain meanvar fallback


def test_floor_param_respected(monkeypatch):
    specs = [("x", "qv_factor"), ("x", "fx_carry"), ("x", "carry_curve")]
    _seed(monkeypatch, {"qv_factor": _flat(0.02), "fx_carry": _flat(0.006), "carry_curve": _flat(0.004)})
    w, _ = meanvar_floored_weights(specs, "2020-01", floor=0.70)
    assert abs(w[("x", "qv_factor")] - 0.70) < 1e-9
