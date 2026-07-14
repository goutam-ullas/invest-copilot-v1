"""Tests for the PIT factor baseline helpers (pure parts)."""
from __future__ import annotations

import pytest

from app.evals import v4_factor_baseline as fb


def test_zscore_within_anchor_is_zero_mean():
    cells = [
        {"anchor": "A", "momentum": 0.1}, {"anchor": "A", "momentum": 0.3},
        {"anchor": "A", "momentum": -0.2}, {"anchor": "B", "momentum": 5.0},
    ]
    fb._zscore_within_anchor(cells, "momentum", "z")
    a = [c["z"] for c in cells if c["anchor"] == "A"]
    assert sum(a) == pytest.approx(0.0, abs=1e-9)
    assert cells[-1]["z"] == 0.0  # singleton anchor


def test_zscore_handles_missing():
    cells = [{"anchor": "A", "momentum": None}, {"anchor": "A", "momentum": 0.2},
             {"anchor": "A", "momentum": 0.4}]
    fb._zscore_within_anchor(cells, "momentum", "z")
    assert cells[0]["z"] is None
    assert cells[1]["z"] is not None


class _FakeConn:
    """Minimal conn stub returning a scripted price series for momentum/vol."""
    def __init__(self, asof, series):
        self._asof = asof      # dict day-> close for _price_asof (ORDER BY DESC LIMIT 1)
        self._series = series  # list of closes for the vol window

    def execute(self, stmt, params):
        sql = str(stmt)
        class _R:
            def __init__(self, rows): self._rows = rows
            def fetchone(self): return self._rows[0] if self._rows else None
            def fetchall(self): return self._rows
        if "ORDER BY ts DESC" in sql:
            # return the close for the requested cutoff
            return _R([(self._asof.get(params["d"]),)] if self._asof.get(params["d"]) else [])
        return _R([(c,) for c in self._series])


def test_momentum_and_lowvol_compute(monkeypatch):
    from datetime import datetime
    from app.engines.expectations import common
    a = common._to_dt("2024-01-02")
    from datetime import timedelta
    asof = {a - timedelta(days=30): 120.0, a - timedelta(days=365): 100.0}
    conn = _FakeConn(asof, [100.0, 101.0, 102.0, 101.5, 103.0] * 6)
    mom = fb._pit_momentum(conn, "AAA", "us", "2024-01-02")
    assert mom == pytest.approx(0.20)  # 120/100 - 1
    lv = fb._pit_lowvol(conn, "AAA", "us", "2024-01-02")
    assert lv is not None and lv <= 0.0  # negative volatility
