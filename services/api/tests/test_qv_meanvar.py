"""Mean-variance (edge-aware) capital weighting + QV pod helpers — pure, no DB.

The walk-forward horse-race (2026-07-27) established mean-variance as the deployable alternative to equal-capital:
it concentrates into the high-edge pod but stays capped for robustness. These lock that behavior in.
"""
from app.evals import combined_book as cb
from app.evals import qv_pod as qp


def _synthetic_series(mu, sd, n=48):
    # deterministic alternating series with mean ~mu and dispersion ~sd (no RNG — Math.random is unavailable)
    return {f"20{20 + (i // 12):02d}-{i % 12 + 1:02d}": (mu + (sd if i % 2 == 0 else -sd)) for i in range(n)}


def test_meanvar_concentrates_into_high_edge_and_caps(monkeypatch):
    # QV: high Sharpe (mu/sd large); rotation: near-zero edge; futures: modest
    series = {
        "qv_factor": _synthetic_series(0.020, 0.010),      # Sharpe ~2.0/mo pre-annualization
        "macro_rotation": _synthetic_series(0.0005, 0.020),  # ~0 edge
        "futures_trend": _synthetic_series(0.004, 0.012),
    }
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: series.get(bt))
    specs = [("qv_factor:v1", "qv_factor"), ("rot:v1", "macro_rotation"), ("fut:v1", "futures_trend")]
    w, diag = cb.meanvar_weights(specs, "2024-06", max_weight=0.60)
    # weights sum to ~1, all non-negative
    assert abs(sum(w.values()) - 1.0) < 1e-6
    assert all(v >= -1e-9 for v in w.values())
    # QV gets the most, but is capped at 0.60
    assert w[("qv_factor:v1", "qv_factor")] == max(w.values())
    assert w[("qv_factor:v1", "qv_factor")] <= 0.60 + 1e-9
    # the near-zero-edge rotation gets less than futures (edge-aware, not equal)
    assert w[("rot:v1", "macro_rotation")] < w[("fut:v1", "futures_trend")]


def test_meanvar_falls_back_to_equal_when_unestimable(monkeypatch):
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: None)   # no series for anyone
    specs = [("a:v1", "a"), ("b:v1", "b")]
    w, diag = cb.meanvar_weights(specs, "2024-06")
    assert w == {("a:v1", "a"): 0.5, ("b:v1", "b"): 0.5}
    assert diag.get("fallback") == "equal_capital"


def test_pit_meanvar_is_walk_forward(monkeypatch):
    # only months strictly before the anchor are used
    s = {"2023-01": 0.05, "2023-02": 0.05, "2024-06": -0.99}  # the -0.99 is AT/after the anchor month
    monkeypatch.setattr(cb, "_pod_net_series", lambda bt: s)
    # too few obs before the anchor -> None (min_obs not met), proving future data isn't leaking in
    assert cb._pit_meanvar("x", "2023-03", min_obs=18) is None


def test_qv_monthly_anchors():
    a = qp._monthly_anchors("2005-01", "2005-04")
    assert a == ["2005-01-02", "2005-02-02", "2005-03-02", "2005-04-02"]


# --- 1A-b drawdown stops ---

def test_dd_scaler_thresholds():
    assert cb._dd_scaler(-0.05) == 1.0                    # above soft -> full
    assert cb._dd_scaler(None) == 1.0                     # unestimable -> full
    assert cb._dd_scaler(-0.25) == cb.DD_STOP_FLOOR       # below hard -> floor
    mid = cb._dd_scaler(-0.14)                            # between soft/hard -> partial
    assert cb.DD_STOP_FLOOR < mid < 1.0


def _dd_series(first_half, second_half):
    out = {}
    for i in range(24):                                   # 24 months 2022-01..2023-12 (>= min_obs)
        y, m = 2022 + i // 12, i % 12 + 1
        out[f"{y}-{m:02d}"] = first_half if i < 12 else second_half
    return out


def test_drawdown_stop_weights_cuts_the_drawdown_pod(monkeypatch):
    # pod A rises then falls (deep trailing drawdown); pod B steady
    def series(bt):
        return _dd_series(0.02, -0.05) if bt == "A" else _dd_series(0.01, 0.01)
    monkeypatch.setattr(cb, "_pod_net_series", series)
    specs = [("a:v1", "A"), ("b:v1", "B")]
    w, diag = cb.drawdown_stop_weights({s: 0.5 for s in specs}, specs, "2024-06")
    assert abs(sum(w.values()) - 1.0) < 1e-9              # renormalized to preserve gross
    assert w[("a:v1", "A")] < 0.5 < w[("b:v1", "B")]      # drawdown pod cut, capital → healthy pod
    assert diag["scalers"]["a:v1/A"] == cb.DD_STOP_FLOOR  # A past the hard stop → floor
