"""Tests for forward scenarios.

The engine's claim is narrow and has to stay narrow: it is arithmetic on
numbers the user supplied, it never predicts, and it never attaches a
probability to anything. Most of these protect that boundary, because it
is the boundary that makes the feature defensible at all.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.lab import backtest as lab_backtest, scenario
from app.migrations.runner import run_migrations


def _months(start_year: int, count: int) -> list[str]:
    out, y, m = [], start_year, 1
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'scenario.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        for asset, family, ret in (
            ("global_equity", "Equity", 0.01),
            ("nominal_bonds", "Bonds", 0.002),
            ("gold", "Real assets", 0.004),
            ("cash", "Cash", 0.001),
        ):
            months = _months(2016, 120)
            conn.execute(text(
                "INSERT INTO lab_asset (asset_id, label, family, first_month, last_month, "
                "observations, is_cash) VALUES (:a, :l, :f, :fm, :lm, :n, :c)"
            ), {
                "a": asset, "l": asset.replace("_", " ").title(), "f": family,
                "fm": months[0], "lm": months[-1], "n": len(months),
                "c": 1 if asset == "cash" else 0,
            })
            for m in months:
                conn.execute(text(
                    "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                    "VALUES (:a, :m, :r)"
                ), {"a": asset, "m": m, "r": ret})
        conn.commit()
    monkeypatch.setattr(lab_backtest, "get_engine", lambda: eng)
    return eng


# --- The arithmetic -----------------------------------------------------------

def test_a_scenario_is_the_weighted_sum_of_its_shocks(db_engine):
    result = scenario.run_scenario(
        {"global_equity": 0.6, "nominal_bonds": 0.4},
        {"global_equity": -0.30, "nominal_bonds": 0.10},
        horizon_years=1, rates_are_annualised=False,
    )
    assert result["nominal_return"] == pytest.approx(0.6 * -0.30 + 0.4 * 0.10)


def test_annualised_rates_compound_over_the_horizon(db_engine):
    result = scenario.run_scenario(
        {"global_equity": 1.0}, {"global_equity": 0.10},
        horizon_years=3, rates_are_annualised=True,
    )
    assert result["nominal_return"] == pytest.approx(1.10 ** 3 - 1)


def test_a_period_move_is_not_compounded(db_engine):
    result = scenario.run_scenario(
        {"global_equity": 1.0}, {"global_equity": 0.10},
        horizon_years=3, rates_are_annualised=False,
    )
    assert result["nominal_return"] == pytest.approx(0.10)


def test_inflation_turns_a_nominal_gain_into_a_real_loss(db_engine):
    """The stagflation lesson, and the reason the real line exists."""
    result = scenario.run_scenario(
        {"global_equity": 1.0}, {"global_equity": 0.05},
        horizon_years=5, inflation=0.09,
    )
    assert result["nominal_return"] > 0
    assert result["real_return"] < 0


def test_an_asset_with_no_stated_shock_is_held_flat_and_named(db_engine):
    """Assuming zero silently is a scenario the user did not describe."""
    result = scenario.run_scenario(
        {"global_equity": 0.6, "gold": 0.4}, {"global_equity": -0.30},
        horizon_years=1, rates_are_annualised=False,
    )
    assert result["assumed_flat"] == ["gold"]
    assert result["nominal_return"] == pytest.approx(0.6 * -0.30)


@pytest.mark.parametrize(
    "weights,shocks,horizon,expected",
    [
        ({}, {"global_equity": -0.3}, 1, "no_weights"),
        ({"global_equity": 0.5}, {}, 1, "weights_do_not_sum_to_one"),
        ({"global_equity": 1.0}, {"tulips": -0.3}, 1, "unknown_shock_asset"),
        ({"global_equity": 1.0}, {}, 0, "horizon_out_of_range"),
        ({"global_equity": 1.0}, {}, 99, "horizon_out_of_range"),
    ],
)
def test_inputs_are_validated_not_normalised(db_engine, weights, shocks, horizon, expected):
    assert scenario.run_scenario(weights, shocks, horizon_years=horizon)["error"] == expected


# --- The boundary -------------------------------------------------------------

def test_a_scenario_never_claims_to_be_a_forecast(db_engine):
    result = scenario.run_scenario({"global_equity": 1.0}, {"global_equity": -0.2})
    assert result["is_forecast"] is False
    assert "not a prediction" in result["what_this_is"]


def test_no_probability_appears_anywhere_in_a_scenario(db_engine):
    """The research rejected probabilistic regime conditioning; so does this."""
    result = scenario.run_scenario({"global_equity": 1.0}, {"global_equity": -0.2})
    forbidden = {"probability", "likelihood", "odds", "chance", "confidence"}
    keys = " ".join(result.keys()).lower()
    assert not any(f in keys for f in forbidden)


def test_no_template_carries_a_probability():
    for template in scenario.TEMPLATES:
        assert "probability" not in template
        assert "likelihood" not in template
        assert "gist" in template and template["gist"]


def test_the_refusals_are_stated_in_the_output(db_engine):
    result = scenario.run_scenario({"global_equity": 1.0}, {"global_equity": -0.2})
    joined = " ".join(result["refusals"]).lower()
    assert "no probability" in joined
    assert "chance-of-reaching-your-goal" in joined
    assert "fitted parameters" in joined


# --- The analogue -------------------------------------------------------------

def test_the_analogue_reports_what_actually_happened(db_engine):
    """A hypothetical beside a fact rather than alone."""
    result = scenario.historical_analogue({"global_equity": 1.0}, months=12)
    assert result["ok"] is True
    assert result["windows"] == 109
    # A constant 1% a month compounds to the same figure in every window.
    assert result["worst"]["return"] == pytest.approx(result["best"]["return"])
    assert "Measured, not modelled" in result["note"]


def test_an_analogue_longer_than_the_record_is_refused(db_engine):
    """Ten years of history cannot show a twenty-year stretch."""
    result = scenario.historical_analogue({"global_equity": 1.0}, months=240)
    assert result["ok"] is False
    assert result["error"] == "window_shorter_than_horizon"
    assert result["months_available"] == 120


def test_scenario_output_passes_the_advice_perimeter(db_engine):
    assert_no_recommendation(
        scenario.run_scenario({"global_equity": 0.6, "cash": 0.4}, {"global_equity": -0.3})
    )
    assert_no_recommendation(scenario.historical_analogue({"global_equity": 1.0}))
