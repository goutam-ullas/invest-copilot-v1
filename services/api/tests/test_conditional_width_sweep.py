import pytest

from app.evals import conditional_width_sweep as cws


def test_width_bucket_and_gap_bucket():
    res = {
        "spot_at_anchor": 100,
        "upside_pct": 0.20,
        "fair_value": {"p10": 70, "p50": 120, "p90": 150},
    }

    assert cws._gap_bucket(res) == "gap_mid"
    assert cws._width_bucket(res) == "width_mid"


def test_with_width_keeps_center_and_recomputes_upside():
    res = {
        "spot_at_anchor": 100,
        "upside_pct": 0.0,
        "fair_value": {"p10": 80, "p50": 100, "p90": 140},
    }

    out = cws._with_width(res, 0.5)

    assert out["fair_value"] == {"p10": 90.0, "p50": 100.0, "p90": 120.0}
    assert out["upside_pct"] == pytest.approx(0.0)
    assert res["fair_value"]["p10"] == 80


def test_bucket_value_regime_gap():
    row = {"regime": "rate_shock", "gap_bucket": "gap_far"}

    assert cws._bucket_value(row, "regime_gap") == "rate_shock|gap_far"
