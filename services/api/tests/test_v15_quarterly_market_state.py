import math

import pytest

from app.fund_policy.v15_quarterly_market_state import (
    ForecastRow,
    evaluate_expanding,
    gaussian_crps,
    paired_t,
    ridge_prediction,
)
from scripts.run_v15_program_a_quarterly_market_state import (
    BOUNDARY,
    EVALUATION_ORIGINAL_INDEX,
    EXCLUDED_ORIGINS,
    FIRST_COMPLETE_ORIGINAL_INDEX,
    consume_attempt,
    product_return,
)


def test_gaussian_crps_at_mean_has_known_value():
    assert gaussian_crps(outcome=0.0, mean=0.0, sigma=1.0) == pytest.approx(
        (math.sqrt(2.0) - 1.0) / math.sqrt(math.pi)
    )


def test_ridge_prediction_keeps_intercept_unpenalized_and_zero_variance_safe():
    prediction = ridge_prediction([[2.0], [2.0], [2.0]], [1.0, 2.0, 3.0], [2.0])
    assert prediction == pytest.approx(2.0)


def test_paired_t_is_positive_for_consistent_improvement():
    assert paired_t([0.1, 0.2, 0.15]) > 0


def test_expanding_evaluation_uses_common_mask_and_conjunctive_guards():
    rows = []
    for index in range(20):
        value = index / 100.0
        rows.append(
            ForecastRow(
                origin=f"o{index:02d}",
                era=(
                    "aggregate_reconstruction_including_splice_boundary"
                    if index < 15
                    else "published_bgs_tri"
                ),
                carry_features=(value,),
                candidate_features=(value, value),
                outcomes=(value, value, value),
            )
        )
    result = evaluate_expanding(
        rows,
        evaluation_start=12,
        excluded_origins={"o14"},
        critical_value=-100.0,
    )
    assert result["summary"]["evaluation_rows"] == 7
    assert {row["origin"] for row in result["scored"]}.isdisjoint({"o14"})
    assert set(result["summary"]["guards"]) == {
        "critical_value",
        "climatology",
        "each_era_positive",
    }


def test_era_guard_requires_exact_named_eras():
    rows = [
        ForecastRow(
            origin=f"o{index:02d}",
            era="wrong_early" if index < 15 else "wrong_late",
            carry_features=(index / 100.0,),
            candidate_features=(index / 100.0, index / 100.0),
            outcomes=(index / 100.0,) * 3,
        )
        for index in range(20)
    ]
    result = evaluate_expanding(
        rows, evaluation_start=12, excluded_origins=set(), critical_value=-100.0
    )
    assert result["summary"]["guards"]["each_era_positive"] is False


def test_frozen_geometry_and_splice_contract_are_exact():
    assert FIRST_COMPLETE_ORIGINAL_INDEX == 5
    assert EVALUATION_ORIGINAL_INDEX == 20
    assert BOUNDARY == "1998-11-30"
    assert EXCLUDED_ORIGINS == {
        "1999-02-26",
        "1999-05-28",
        "1999-08-31",
        "1999-11-30",
    }


def test_trailing_return_uses_exactly_four_quarters():
    rows = [{"r": "0.1"}] * 5
    assert product_return(rows, start=0, field="r") == pytest.approx(1.1**4 - 1.0)


def test_attempt_marker_is_atomic_and_mode_0600(tmp_path):
    marker = tmp_path / "attempt.json"
    consume_attempt(marker)
    assert marker.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        consume_attempt(marker)
