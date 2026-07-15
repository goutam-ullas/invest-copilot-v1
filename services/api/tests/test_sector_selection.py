"""Tests for S1 sector-conditional selection deterministic pieces."""
from __future__ import annotations

from app.evals.sector_selection_model import _ridge, _standardize_cells


def test_ridge_recovers_linear_coefs():
    X = [[1, 0], [0, 1], [1, 1], [-1, 0], [0, -1]] * 20
    y = [2, -1, 1, -2, 1] * 20
    c = _ridge(X, y, 1.0)
    assert abs(c[0] - 2) < 0.2 and abs(c[1] + 1) < 0.2


def test_standardize_sets_xz_and_demeans_y():
    cells = [{"anchor": "2020-01-02", "sector": "T", "realized": 0.1, "feats": {"mom_12_1": 2.0}},
             {"anchor": "2020-01-02", "sector": "T", "realized": -0.1, "feats": {"mom_12_1": -2.0}},
             {"anchor": "2020-01-02", "sector": "T", "realized": 0.0, "feats": {"mom_12_1": 0.0}}]
    _standardize_cells(cells)
    assert all("xz" in c and "ydem" in c for c in cells)
    assert abs(sum(c["ydem"] for c in cells)) < 1e-9         # y demeaned within group
    assert len(cells[0]["xz"]) >= 21                          # full feature vector


def test_standardize_missing_feature_is_zero():
    cells = [{"anchor": "2020-01-02", "sector": "T", "realized": 0.1, "feats": {}},
             {"anchor": "2020-01-02", "sector": "T", "realized": -0.1, "feats": {}},
             {"anchor": "2020-01-02", "sector": "T", "realized": 0.0, "feats": {}}]
    _standardize_cells(cells)
    assert all(v == 0.0 for v in cells[0]["xz"])              # no data -> neutral
