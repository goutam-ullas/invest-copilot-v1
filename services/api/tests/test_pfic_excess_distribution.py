"""Tests for the section 1291 computation.

These pin *properties and structure* — that allocation is ratable and sums to
the gain, that older slices carry more interest, that losses are not allocated,
that an uncovered rate refuses rather than guesses. They do not certify the
statutory result: the worked examples that would do that must come from the
reviewing tax professional and be added here as fixtures before the calculator
is public. `test_engine_is_marked_unreviewed` fails deliberately when someone
flips the review flag without adding them.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.engines.pfic import rates
from app.engines.pfic.excess_distribution import (
    _compound_daily,
    compute_disposition,
    filing_due_date,
)
from app.engines.pfic.holding_period import (
    Lot,
    allocate_ratably,
    holding_period_days,
    split_proceeds_across_lots,
)


# ------------------------------------------------------------- review gate


def test_engine_is_marked_unreviewed() -> None:
    """The calculator must not be shippable on an engineer's reading of the code.

    When a reviewer signs off, this test should be replaced by their worked
    examples — not simply deleted.
    """
    assert rates.REVIEW_STATUS == "unreviewed"
    assert rates.is_reviewed() is False
    assert not rates.REVIEW_SIGNOFF


def test_results_carry_their_review_status_and_sources() -> None:
    result = _simple_disposition()
    assert result["review_status"] == "unreviewed"
    assert "SECTION_6621_UNDERPAYMENT_BY_QUARTER" in result["sources"]
    assert "state_and_local_tax" in result["not_modelled"]


# ------------------------------------------------------------- allocation


def test_allocation_is_ratable_and_sums_to_the_amount() -> None:
    by_year = allocate_ratably(10_000.0, date(2020, 1, 1), date(2023, 12, 31))
    assert sum(by_year.values()) == pytest.approx(10_000.0)
    assert sorted(by_year) == [2020, 2021, 2022, 2023]


def test_allocation_is_per_day_not_per_year() -> None:
    """A part-year holding gets a part-year slice, not a whole one."""
    by_year = allocate_ratably(365.0, date(2021, 12, 31), date(2022, 1, 30))
    assert 2021 not in by_year  # holding starts the day after acquisition
    assert by_year[2022] == pytest.approx(365.0)


def test_leap_year_days_are_counted() -> None:
    by_year = allocate_ratably(366.0, date(2023, 12, 31), date(2024, 12, 31))
    assert by_year[2024] == pytest.approx(366.0)


def test_empty_holding_period_allocates_nothing() -> None:
    assert allocate_ratably(100.0, date(2024, 5, 1), date(2024, 5, 1)) == {}
    assert holding_period_days(date(2024, 5, 1), date(2024, 4, 1)) == 0


# ------------------------------------------------------------- lots / FIFO


def test_units_are_taken_first_in_first_out() -> None:
    lots = [
        Lot(acquired=date(2021, 1, 1), units=100, cost=1000),
        Lot(acquired=date(2019, 1, 1), units=50, cost=250),
    ]
    taken = split_proceeds_across_lots(lots, units_sold=80, price_per_unit=20)
    assert [t[0].acquired for t in taken] == [date(2019, 1, 1), date(2021, 1, 1)]
    assert taken[0][1] == 50 and taken[1][1] == 30
    assert taken[0][2] == pytest.approx(250.0)  # whole older lot's basis
    assert taken[1][2] == pytest.approx(300.0)  # 30/100 of the newer lot


def test_a_sip_is_many_lots_not_one() -> None:
    """Each instalment carries its own holding period.

    Collapsing a SIP into one lot dated at the first instalment would overstate
    the interest charge, so the split must preserve per-instalment dates.
    """
    sip = [Lot(acquired=date(2020, m, 1), units=10, cost=1000) for m in range(1, 13)]
    taken = split_proceeds_across_lots(sip, units_sold=120, price_per_unit=200)
    assert len(taken) == 12
    assert {t[0].acquired.month for t in taken} == set(range(1, 13))


# ------------------------------------------------------------- interest


def test_interest_compounds_and_grows_with_time() -> None:
    short, _ = _compound_daily(1000.0, date(2023, 1, 1), date(2023, 7, 1))
    long, _ = _compound_daily(1000.0, date(2021, 1, 1), date(2024, 1, 1))
    assert 0 < short < long


def test_interest_trace_is_per_quarter_and_continuous() -> None:
    _, trace = _compound_daily(1000.0, date(2022, 1, 1), date(2023, 1, 1))
    assert [row["period"] for row in trace] == ["2022Q1", "2022Q2", "2022Q3", "2022Q4"]
    assert sum(row["days"] for row in trace) == 365
    for earlier, later in zip(trace, trace[1:]):
        assert earlier["closing_balance"] == pytest.approx(later["opening_balance"])


def test_no_interest_over_an_empty_period() -> None:
    accrued, trace = _compound_daily(1000.0, date(2023, 1, 1), date(2023, 1, 1))
    assert accrued == 0.0 and trace == []


def test_filing_due_date_is_the_following_april() -> None:
    assert filing_due_date(2020) == date(2021, 4, 15)


# ------------------------------------------------------------- disposition


def _simple_disposition(**overrides):
    # Disposing in 2023 keeps the whole computation inside the provisional rate
    # table: the interest charge runs to filing_due_date(2023) = 2024-04-15, and
    # the table currently ends at 2024Q4. A 2024 disposition would (correctly)
    # refuse for want of 2025 rates — see test_uncovered_rates_refuse_rather_than_guess.
    kwargs = dict(
        lots=[Lot(acquired=date(2020, 1, 1), units=100, cost=10_000)],
        units_sold=100,
        price_per_unit=200.0,
        disposition_date=date(2023, 6, 30),
    )
    kwargs.update(overrides)
    return compute_disposition(**kwargs)


def test_disposition_produces_an_auditable_year_by_year_derivation() -> None:
    result = _simple_disposition()
    assert result["ok"] is True
    years = [row["year"] for row in result["years"]]
    assert years == [2020, 2021, 2022, 2023]
    allocated = sum(row["allocated"] for row in result["years"])
    assert allocated == pytest.approx(result["total_gain"], rel=1e-6)


def test_current_year_slice_carries_no_interest() -> None:
    result = _simple_disposition()
    current = [r for r in result["years"] if r["treatment"] == "current_year_ordinary"]
    assert len(current) == 1 and current[0]["year"] == 2023
    assert current[0]["interest"] == 0.0


def test_older_slices_carry_more_interest_than_newer_ones() -> None:
    """The deferral fiction is the whole mechanism; assert its direction."""
    result = _simple_disposition()
    prior = [r for r in result["years"] if r["treatment"] == "prior_year_deferred"]
    interests = [r["interest"] for r in prior]
    assert interests == sorted(interests, reverse=True)
    assert interests[0] > interests[-1] > 0


def test_totals_are_internally_consistent() -> None:
    result = _simple_disposition()
    expected = (
        result["deferred_tax"] + result["interest_charge"] + result["current_year_tax"]
    )
    # Exact: total_charge is published as the sum of the published components.
    assert result["total_charge"] == pytest.approx(expected, abs=0.005)
    # The ratio is published rounded to 4dp, so it must reproduce from the
    # published totals to within half of that last place — not tighter.
    assert result["share_of_gain_consumed"] == pytest.approx(
        result["total_charge"] / result["total_gain"], abs=5e-5
    )


def test_a_longer_holding_is_punished_harder() -> None:
    short = _simple_disposition(
        lots=[Lot(acquired=date(2022, 1, 1), units=100, cost=10_000)]
    )
    long = _simple_disposition(
        lots=[Lot(acquired=date(2020, 1, 1), units=100, cost=10_000)]
    )
    assert long["share_of_gain_consumed"] > short["share_of_gain_consumed"]


def test_a_loss_is_not_allocated() -> None:
    result = _simple_disposition(price_per_unit=50.0)
    assert result["ok"] is True
    assert result["total_charge"] == 0.0
    assert result["years"] == []
    assert "loss" in result["note"].lower()


# ------------------------------------------------------------- refusals


def test_uncovered_rates_refuse_rather_than_guess() -> None:
    """A period outside the rate tables must fail loudly, not silently assume."""
    result = _simple_disposition(
        lots=[Lot(acquired=date(2008, 1, 1), units=100, cost=10_000)]
    )
    assert result["ok"] is False
    assert result["error"] == "rate_coverage_gap"
    assert result["missing"], "the refusal must name what is missing"
    assert any("underpayment_rate" in m for m in result["missing"])


def test_coverage_gaps_names_each_missing_input() -> None:
    gaps = rates.coverage_gaps(date(2018, 1, 1), date(2018, 12, 31))
    assert all(g.startswith("underpayment_rate:2018Q") for g in gaps)
    assert len(gaps) == 4


@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({"lots": []}, "no_lots"),
        ({"units_sold": 0}, "units_sold_must_be_positive"),
        ({"price_per_unit": -1}, "price_must_not_be_negative"),
        ({"units_sold": 10_000}, "units_sold_exceeds_units_held"),
        ({"disposition_date": date(2019, 1, 1)}, "disposition_not_after_acquisition"),
        (
            {"lots": [Lot(acquired=date(2020, 1, 1), units=-5, cost=100)]},
            "units_must_be_positive",
        ),
    ],
)
def test_invalid_inputs_are_refused(overrides, expected) -> None:
    result = _simple_disposition(**overrides)
    assert result["ok"] is False and result["error"] == expected


def test_never_raises_on_unexpected_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.engines.pfic.excess_distribution.split_proceeds_across_lots",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    result = _simple_disposition()
    assert result["ok"] is False and "boom" in result["error"]
