from __future__ import annotations

import pytest

from app.fund_policy.v15_program_a_asof_features import build_lagged_linker_features


def _row(day: str, isin: str = "L1") -> dict[str, str]:
    return {
        "observation_date": day,
        "linker_isin": isin,
        "linker_residual_years": "9.5",
        "real_yield_percent": "0.5",
        "nominal_left_isin": "N1",
        "nominal_left_years": "8.0",
        "nominal_right_isin": "N2",
        "nominal_right_years": "12.0",
        "matched_nominal_yield_percent": "2.5",
        "derived_breakeven_percent": "2.0",
    }


def test_features_are_unavailable_until_next_calendar_month():
    features = build_lagged_linker_features([_row("2020-01-31")])
    assert features[0]["forecast_origin_month"] == "2020-02"
    assert features[0]["forecast_origin_not_before"] == "2020-02-29"
    assert features[0]["lag_rule"] == "following_month_end"


def test_switch_flag_preserves_bond_identity_change():
    features = build_lagged_linker_features(
        [_row("2020-01-31"), _row("2020-02-28", "L2")]
    )
    assert [row["linker_switch"] for row in features] == [0, 1]


def test_duplicate_observation_date_is_rejected():
    with pytest.raises(ValueError, match="strictly increasing"):
        build_lagged_linker_features([_row("2020-01-31"), _row("2020-01-31", "L2")])


def test_year_end_rolls_to_following_month_end():
    features = build_lagged_linker_features([_row("2020-12-31")])
    assert features[0]["forecast_origin_not_before"] == "2021-01-31"


def test_nominal_constituents_and_interpolation_are_retained():
    features = build_lagged_linker_features([_row("2020-01-31")])
    assert features[0]["nominal_left_isin"] == "N1"
    assert features[0]["nominal_right_isin"] == "N2"
    assert features[0]["nominal_interpolation_span_years"] == 4.0
    assert features[0]["nominal_interpolation_weight"] == pytest.approx(0.375)
