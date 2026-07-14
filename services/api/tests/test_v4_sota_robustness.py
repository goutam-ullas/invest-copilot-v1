"""Tests for the Workstream D robustness harness (slicing helpers)."""
from __future__ import annotations

import pytest

from app.evals import v4_sota_robustness as rob


def _mrow(anchor, sector, horizon, implied, realized, crps=1.0, coverage=1.0):
    return {
        "anchor": anchor, "sector": sector, "horizon": horizon,
        "implied_return": implied, "realized_return": realized,
        "crps": crps, "coverage": coverage,
    }


def test_slice_computes_sn_and_pooled():
    rows = [
        _mrow("A", "Tech", 365, 0.30, 0.30),
        _mrow("A", "Tech", 365, 0.10, 0.10),
        _mrow("A", "Tech", 365, -0.10, -0.10),
        _mrow("A", "Energy", 365, 0.20, 0.20),
        _mrow("A", "Energy", 365, 0.00, 0.00),
        _mrow("A", "Energy", 365, -0.20, -0.20),
    ]
    m = rob._slice(rows, 365)
    assert m["n"] == 6
    assert m["sn_ic"] == pytest.approx(1.0)   # perfect within-sector order
    assert m["pooled_ic"] == pytest.approx(1.0)
    assert m["coverage"] == pytest.approx(1.0)


def test_slice_filters_by_horizon():
    rows = [_mrow("A", "Tech", 365, 0.1, 0.1), _mrow("A", "Tech", 180, 0.2, 0.2)]
    assert rob._slice(rows, 365)["n"] == 1


def test_loso_drops_each_sector_and_reports_delta():
    # ab ranks within-sector perfectly; orig reversed within sector -> ab delta > 0
    orig, ab = [], []
    for sector, names in (("Tech", [0.3, 0.1, -0.1]), ("Energy", [0.2, 0.0, -0.2])):
        mean = sum(names) / len(names)
        for real in names:
            orig.append(_mrow("A", sector, 365, mean - (real - mean), real))
            ab.append(_mrow("A", sector, 365, real, real))
    out = rob._loso(orig, ab, 365)
    assert {d["dropped_sector"] for d in out} == {"Tech", "Energy"}
    for d in out:
        assert d["sn_ic_delta"] > 0  # gain survives dropping either sector


def test_per_sector_within_ic():
    rows = [
        _mrow("A", "Tech", 365, 0.3, 0.3),
        _mrow("A", "Tech", 365, 0.1, 0.1),
        _mrow("A", "Tech", 365, -0.1, -0.1),
    ]
    out = rob._per_sector_within_ic(rows, 365)
    assert out["Tech"]["n"] == 3
    assert out["Tech"]["within_ic"] == pytest.approx(1.0)
