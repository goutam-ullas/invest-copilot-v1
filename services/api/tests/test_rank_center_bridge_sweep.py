import pytest

from app.evals import rank_center_bridge_sweep as rcb


def test_center_bridge_moves_p50_and_preserves_width():
    res = {
        "spot_at_anchor": 100,
        "upside_pct": 0.0,
        "fair_value": {"p10": 80, "p50": 100, "p90": 130},
    }

    out = rcb._center_bridge(res, signal_z=2.0, lam=0.10, ret_scale=0.50)

    assert out["fair_value"]["p50"] == pytest.approx(110.0)
    assert out["fair_value"]["p10"] == pytest.approx(90.0)
    assert out["fair_value"]["p90"] == pytest.approx(140.0)
    assert out["upside_pct"] == pytest.approx(0.10)
    assert res["fair_value"]["p50"] == 100


def test_anchor_zscores_are_anchor_local():
    rows = [
        {"anchor": "a", "signal": 1.0},
        {"anchor": "a", "signal": 3.0},
        {"anchor": "b", "signal": 100.0},
        {"anchor": "b", "signal": 104.0},
    ]

    rcb._attach_anchor_zscores(rows, ("signal",))

    assert rows[0]["signal_z"] == pytest.approx(-1.0)
    assert rows[1]["signal_z"] == pytest.approx(1.0)
    assert rows[2]["signal_z"] == pytest.approx(-1.0)
    assert rows[3]["signal_z"] == pytest.approx(1.0)


def test_p50_return_scale_falls_back_for_flat_anchor():
    rows = [
        {"notch": {"spot_at_anchor": 100, "fair_value": {"p50": 100}}},
        {"notch": {"spot_at_anchor": 100, "fair_value": {"p50": 100}}},
    ]

    assert rcb._p50_return_scale(rows) == pytest.approx(0.25)
