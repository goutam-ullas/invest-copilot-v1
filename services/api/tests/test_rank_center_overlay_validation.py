"""Pure-helper tests for the rank-center overlay (technique reused by the
sector-neutral repair). Covers the quantile translate, per-anchor proxy
z-scoring, the lambda scorer, and leave-one-anchor-out selection.
"""
from __future__ import annotations

import pytest

from app.evals import rank_center_overlay_validation as rco


def test_translate_shifts_and_clamps():
    q = {"p10": 90.0, "p50": 100.0, "p90": 110.0}
    up = rco._translate(q, 5.0)
    assert up == {"p10": 95.0, "p50": 105.0, "p90": 115.0}
    # positivity clamp
    down = rco._translate({"p10": 1.0, "p50": 2.0, "p90": 3.0}, -10.0)
    assert all(v >= 0.01 for v in down.values())


def test_proxy_z_by_anchor_is_zero_mean_within_anchor():
    rows = [
        {"anchor": "A", "proxy": 1.0},
        {"anchor": "A", "proxy": 3.0},
        {"anchor": "A", "proxy": 5.0},
        {"anchor": "B", "proxy": 10.0},
    ]
    rco._proxy_z_by_anchor(rows)
    a = [r["proxy_z"] for r in rows if r["anchor"] == "A"]
    assert sum(a) == pytest.approx(0.0, abs=1e-9)
    # single-member anchor -> z 0
    assert rows[-1]["proxy_z"] == 0.0


def test_score_recovers_rank_from_proxy_tilt():
    # Build rows where the proxy is perfectly aligned with realized return but
    # the base p50 has no rank; a positive lambda should lift rank_ic.
    spot = 100.0
    rows = []
    for i, real in enumerate([0.30, 0.10, -0.10, -0.30]):
        rows.append({
            "anchor": "A",
            "sector": "Tech",
            "spot": spot,
            "proxy": real,            # proxy == truth
            "realized_ret": real,
            "final_q": {"p10": 80.0, "p50": 100.0, "p90": 120.0},  # flat center
        })
    rco._proxy_z_by_anchor(rows)
    flat = rco._score(rows, 0.0)
    tilted = rco._score(rows, 0.25)
    # flat center gives all-equal signal -> undefined/low rank; tilt injects order
    assert tilted["rank_ic"] is not None
    assert tilted["rank_ic"] > (flat["rank_ic"] or 0.0)


def test_loo_returns_selected_lambdas():
    rows = []
    for anchor in ("A", "B"):
        for real in [0.30, 0.10, -0.10, -0.30]:
            rows.append({
                "anchor": anchor,
                "sector": "Tech",
                "spot": 100.0,
                "proxy": real,
                "realized_ret": real,
                "final_q": {"p10": 80.0, "p50": 100.0, "p90": 120.0},
            })
    rco._proxy_z_by_anchor(rows)
    out = rco._loo(rows, (0.0, 0.1, 0.25))
    assert set(out["selected_lambdas"].keys()) == {"A", "B"}
    assert out["held_out_rank_ic"] is not None
