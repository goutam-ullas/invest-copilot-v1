"""Tests for the significance/power harness."""
from __future__ import annotations

import math
import pytest

from app.evals import forecast_significance as fs


def _row(sym, anchor, implied, realized, crps=1.0, sector="Tech", horizon=365):
    return {"symbol": sym, "anchor": anchor, "horizon": horizon, "sector": sector,
            "implied_return": implied, "realized_return": realized, "crps": crps}


def _panel(noise_a=0.0, seed=1):
    import random
    rng = random.Random(seed)
    rows = []
    for anc in ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02"):
        for i in range(12):
            real = rng.uniform(-0.4, 0.4)
            rows.append(_row(f"S{i}", anc, real + rng.gauss(0, noise_a), real,
                             crps=abs(rng.gauss(0, 1))))
    return rows


def test_bootstrap_ci_brackets_point():
    rows = _panel(noise_a=0.05)
    out = fs.bootstrap_ci(rows, "pooled_ic", n_boot=300)
    lo, hi = out["ci95"]
    assert lo is not None and hi is not None
    assert lo <= out["point"] <= hi
    assert out["se"] is not None


def test_paired_diff_detects_clear_winner():
    # A tracks truth well (low noise); B is pure noise -> A's IC clearly higher
    import random
    rng = random.Random(3)
    a, b = [], []
    for anc in ("2022-01-03", "2023-01-03", "2024-01-02", "2025-01-02"):
        for i in range(15):
            real = rng.uniform(-0.4, 0.4)
            k = dict(symbol=f"S{i}", anchor=anc, horizon=365, sector="Tech",
                     realized_return=real, crps=1.0)
            a.append({**k, "implied_return": real + rng.gauss(0, 0.02)})
            b.append({**k, "implied_return": rng.gauss(0, 0.3)})
    d = fs.paired_diff(a, b, "pooled_ic", n_boot=500)
    assert d["diff_point"] > 0
    assert d["min_detectable_effect_80pw"] is not None
    assert d["significant_5pct"] is True


def test_dm_test_sign_and_significance():
    # A lower CRPS than B on average, with variance -> mean_diff < 0, significant
    import random
    rng = random.Random(7)
    a, b = [], []
    for i in range(60):
        k = dict(symbol=f"S{i}", anchor="2022-01-03", horizon=365, sector="Tech",
                 implied_return=0.0, realized_return=0.0)
        # independent noise so the per-cell DIFFERENCE varies (sd>0)
        a.append({**k, "crps": abs(rng.gauss(1.0, 0.3))})
        b.append({**k, "crps": abs(rng.gauss(2.0, 0.3))})
    dm = fs.dm_test_crps(a, b)
    assert dm["mean_diff"] < 0
    assert dm["a_better_crps"] is True
    assert dm["significant_5pct"] is True


def test_per_anchor_sign_test_underpowered_note():
    a = _panel(noise_a=0.02, seed=5)
    b = _panel(noise_a=0.5, seed=6)
    out = fs.per_anchor_ic_delta(a, b, ic="sn_ic")
    assert out["n_anchors"] == 4
    assert out["sign_test_p"] is not None
    assert "underpowered" in out["note"]


def test_mde_scales_with_z_constant():
    assert fs._MDE_Z == pytest.approx(2.8016, abs=1e-3)


def test_full_metric_panel():
    # top-ranked names have higher realized -> positive spread + hit rate + corr
    rows = []
    for anchor in ("A", "B"):
        for imp, real in [(0.3, 0.4), (0.1, 0.15), (-0.1, -0.05), (-0.3, -0.35), (0.2, 0.25)]:
            rows.append({"anchor": anchor, "sector": "Tech", "implied_return": imp,
                         "realized_return": real, "crps": None})
    assert fs.top_bottom_spread(rows) > 0
    assert fs.directional_hit_rate(rows) >= 0.8
    assert fs.magnitude_corr(rows) > 0.8
    assert fs.mean_abs_error(rows) is not None
    assert fs.mean_crps(rows) is None                  # point ranker: no distribution
    # all appear in METRICS so compare()/panel cover them
    for m in ("pooled_ic", "sn_ic", "top_bottom_spread", "directional_hit_rate",
              "magnitude_corr", "mean_abs_error"):
        assert m in fs.METRICS
