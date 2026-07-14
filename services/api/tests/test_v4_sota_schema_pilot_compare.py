"""Tests for the schema-v2 pilot comparator (pure helpers)."""
from __future__ import annotations

import pytest

from app.evals import v4_sota_schema_pilot_compare as cmp


def _mrow(sector, implied, realized, spot=100.0, p10=None, p50=None, p90=None):
    p50 = spot * (1 + implied) if p50 is None else p50
    return {
        "anchor": "A", "sector": sector, "horizon": 365,
        "implied_return": implied, "realized_return": realized,
        "spot": spot, "realized_price": spot * (1 + realized),
        "quantiles": {"p10": p10 if p10 is not None else p50 * 0.8,
                      "p50": p50, "p90": p90 if p90 is not None else p50 * 1.2},
        "signed_error": (p50 / spot - 1.0) - realized,
    }


def test_upside_miss_rate_counts_realized_above_p90():
    rows = [
        _mrow("Tech", 0.0, 0.50),   # realized +50%, p90=+20% -> over
        _mrow("Tech", 0.0, 0.05),   # inside
        _mrow("Tech", 0.0, -0.50),  # realized -50%, p10=-20% -> under
    ]
    s = cmp._upside_stats(rows, 365)
    assert s["n"] == 3
    assert s["upside_miss_rate"] == pytest.approx(1 / 3)
    assert s["downside_miss_rate"] == pytest.approx(1 / 3)


def test_winner_signed_error_only_uses_winners():
    rows = [
        _mrow("Tech", 0.0, 0.40),   # winner: signed err = 0 - 0.40 = -0.40
        _mrow("Tech", 0.0, -0.30),  # loser: excluded
    ]
    s = cmp._upside_stats(rows, 365)
    assert s["winner_mean_signed_error"] == pytest.approx(-0.40)


def test_compare_reports_v1_and_v2_sections():
    v1 = [_mrow("Tech", 0.1, 0.1), _mrow("Tech", 0.2, 0.2), _mrow("Tech", -0.1, -0.1)]
    v2 = [_mrow("Tech", 0.1, 0.1), _mrow("Tech", 0.2, 0.2), _mrow("Tech", -0.1, -0.1)]
    out = cmp._compare(v1, v2, 365)
    assert set(out.keys()) == {"overall", "per_sector_within_ic", "upside"}
    assert out["overall"]["v1"]["n"] == 3
    assert out["per_sector_within_ic"]["v2"]["Tech"]["within_ic"] == pytest.approx(1.0)
