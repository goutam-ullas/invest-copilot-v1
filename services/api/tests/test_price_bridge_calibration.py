import pytest

from app.evals import price_bridge_calibration as pbc


def test_quantile_shrink_blends_notch_to_analyst():
    notch = {"p10": 80, "p50": 100, "p90": 130}
    analyst = {"p10": 90, "p50": 120, "p90": 170}

    assert pbc._quantile_shrink(notch, analyst, 0.0) == {
        "p10": 80.0, "p50": 100.0, "p90": 130.0}
    assert pbc._quantile_shrink(notch, analyst, 0.5) == {
        "p10": 85.0, "p50": 110.0, "p90": 150.0}
    assert pbc._quantile_shrink(notch, analyst, 1.0) == {
        "p10": 90.0, "p50": 120.0, "p90": 170.0}


def test_center_shrink_keeps_notch_width():
    notch = {"p10": 80, "p50": 100, "p90": 130}
    analyst = {"p10": 90, "p50": 120, "p90": 170}

    out = pbc._center_shrink_notch_width(notch, analyst, 0.5)

    assert out == {"p10": 90.0, "p50": 110.0, "p90": 140.0}


def test_width_only_keeps_center_and_scales_width():
    notch = {"p10": 80, "p50": 100, "p90": 130}

    out = pbc._width_only(notch, 1.5)

    assert out == {"p10": 70.0, "p50": 100.0, "p90": 145.0}


def test_with_quantiles_recomputes_upside():
    base = {"spot_at_anchor": 100, "fair_value": {"p50": 100},
            "upside_pct": 0.0}

    out = pbc._with_quantiles(base, {"p10": 90, "p50": 120, "p90": 150})

    assert out["upside_pct"] == pytest.approx(0.2)
    assert out["fair_value"]["p50"] == 120
    assert base["upside_pct"] == 0.0
