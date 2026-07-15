"""Tests for P1 deterministic pieces: factor transforms, ridge, anchor grid, betas."""
from __future__ import annotations

import math

from app.evals import factor_panel as fp
from app.evals import macro_factor_backtest as bt
from app.engines.expectations.common import _to_dt


def test_extended_anchors_are_quarterly_and_deep():
    a = bt.extended_anchors()
    assert a[0] == "2015-01-02"
    assert "2020-04-01" in a and "2026-04-01" in a
    # no 2026 H2 (unresolved), strictly increasing
    assert all(x < y for x, y in zip(a, a[1:]))
    assert "2026-07-01" not in a


def test_weekly_innovations_dlevel_and_logret():
    # synthetic ascending daily series
    from datetime import datetime, timedelta
    base = datetime(2020, 1, 1)
    series = [(base + timedelta(days=i), 100.0 + i) for i in range(400)]  # +1/day
    as_of = base + timedelta(days=399)
    innov = fp._weekly_innovations(series, "dlevel", as_of, lookback_weeks=10)
    # each weekly first-difference of a +1/day level over 7 days ~ +7
    vals = list(innov.values())
    assert vals and all(abs(v - 7.0) < 1e-6 for v in vals)


def test_weekly_innovations_logret_positive_when_rising():
    from datetime import datetime, timedelta
    base = datetime(2020, 1, 1)
    series = [(base + timedelta(days=i), 100.0 * (1.001 ** i)) for i in range(400)]
    as_of = base + timedelta(days=399)
    innov = fp._weekly_innovations(series, "logret", as_of, lookback_weeks=10)
    assert innov and all(v > 0 for v in innov.values())


def test_ridge_recovers_linear_signal():
    # y = 2*x0 - 1*x1 ; ridge should recover the sign/ordering of predictions
    import random
    rng = random.Random(0)
    X, y = [], []
    for _ in range(200):
        x0, x1 = rng.gauss(0, 1), rng.gauss(0, 1)
        X.append([x0, x1])
        y.append(2 * x0 - 1 * x1 + rng.gauss(0, 0.01))
    model = bt._ridge_fit(X, y, alpha=1.0)
    # a point with high x0, low x1 should predict higher than its opposite
    hi = bt._ridge_pred(model, [2.0, -2.0])
    lo = bt._ridge_pred(model, [-2.0, 2.0])
    assert hi > lo


def test_zmap_standardizes_and_orders():
    z = bt._zmap({"A": 10.0, "B": 0.0, "C": -10.0})
    assert z["A"] > 0 > z["C"]
    assert abs(sum(z.values())) < 1e-9          # mean 0


def test_zmap_too_thin_returns_empty():
    assert bt._zmap({"A": 1.0, "B": 2.0}) == {}


def test_factor_frame_coerces_string_asof(monkeypatch):
    # factor_frame must accept a string as_of (backtest passes anchors as strings)
    import app.evals.factor_panel as mod
    monkeypatch.setattr(mod, "load_series", lambda conn, sid, region="us": [])
    frame = mod.factor_frame(None, as_of="2020-01-02")   # must not raise
    assert isinstance(frame, dict)
