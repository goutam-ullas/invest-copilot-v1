"""Tests for the PIT fundamentals assembler + leak audit."""
from __future__ import annotations

import pytest

from app.evals import pit_fundamentals as pf


class _FakeConn:
    """Returns scripted _fact_series output keyed by concept-tuple identity."""
    def __init__(self, script):
        self._script = script  # dict: concept_key -> {anchor -> [(period, val), ...]}

    def execute(self, *a, **k):
        raise NotImplementedError  # _fact_series is monkeypatched instead


def _patch_series(monkeypatch, script):
    def fake_fact_series(conn, *, symbol, concepts, anchor, fp="FY", limit=6):
        # map concept tuple to a label via identity of the module-level tuples
        if concepts is pf.REVENUE_CONCEPTS:
            key = "rev"
        elif concepts is pf.OPERATING_INCOME_CONCEPTS:
            key = "oi"
        elif concepts is pf.DA_CONCEPTS:
            key = "da"
        elif concepts is pf.SHARES_CONCEPTS:
            key = "sh"
        else:
            key = "?"
        return script.get(key, {}).get(anchor, [])
    monkeypatch.setattr(pf, "_fact_series", fake_fact_series)


def test_pit_fundamentals_computes_growth_and_margin(monkeypatch):
    # DESC by period: latest first. Revenue 120 (2024) from 100 (2023) ... 60 (2020)
    script = {
        "rev": {"2025-01-02": [("2024-12-31", 120.0), ("2023-12-31", 100.0),
                               ("2022-12-31", 80.0), ("2021-12-31", 60.0)]},
        "oi": {"2025-01-02": [("2024-12-31", 36.0), ("2021-12-31", 12.0)]},
        "da": {"2025-01-02": [("2024-12-31", 6.0)]},
        "sh": {"2025-01-02": [("2024-12-31", 95.0), ("2021-12-31", 100.0)]},
    }
    _patch_series(monkeypatch, script)
    out = pf.pit_fundamentals(_FakeConn(script), symbol="X", anchor="2025-01-02")
    assert out["revenue_growth_1y"] == pytest.approx(0.20, abs=1e-3)             # 120/100-1
    assert out["revenue_cagr"] == pytest.approx((120/60) ** (1/3) - 1, abs=1e-3)  # over 3 spans
    assert out["operating_margin_latest"] == pytest.approx(0.30, abs=1e-3)       # 36/120
    assert out["operating_margin_trend"] == pytest.approx(0.10, abs=1e-3)        # 0.30 - (12/60)
    assert out["ebitda_margin_latest"] == pytest.approx((36 + 6) / 120, abs=1e-3)
    assert out["share_growth_annual"] < 0                              # buyback => dilution negative


def test_pit_fundamentals_none_when_thin(monkeypatch):
    _patch_series(monkeypatch, {"rev": {"a": [("2024-12-31", 100.0)]}})  # only 1 period
    assert pf.pit_fundamentals(_FakeConn({}), symbol="X", anchor="a") is None


def test_leak_audit_flags_identical_across_anchors(monkeypatch):
    # Same numbers at both anchors -> looks like a leak (non-PIT)
    same = [("2024-12-31", 100.0), ("2023-12-31", 90.0)]
    script = {
        "rev": {"2022-01-03": same, "2025-01-02": same},
        "oi": {"2022-01-03": [("2024-12-31", 20.0)], "2025-01-02": [("2024-12-31", 20.0)]},
        "da": {}, "sh": {},
    }
    _patch_series(monkeypatch, script)
    out = pf.leak_audit(_FakeConn(script), symbols=["X"], anchors=["2022-01-03", "2025-01-02"])
    assert out["pit_clean"] is False
    assert out["feature_verdict"]["revenue_growth_1y"]["suspected_leak"] is True


def test_leak_audit_passes_when_features_move(monkeypatch):
    script = {
        "rev": {"2022-01-03": [("2021-12-31", 80.0), ("2020-12-31", 70.0)],
                "2025-01-02": [("2024-12-31", 120.0), ("2023-12-31", 100.0)]},
        "oi": {"2022-01-03": [("2021-12-31", 16.0)],
               "2025-01-02": [("2024-12-31", 36.0)]},
        "da": {}, "sh": {},
    }
    _patch_series(monkeypatch, script)
    out = pf.leak_audit(_FakeConn(script), symbols=["X"], anchors=["2022-01-03", "2025-01-02"])
    assert out["pit_clean"] is True
