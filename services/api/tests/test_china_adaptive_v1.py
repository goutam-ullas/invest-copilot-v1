from copy import deepcopy

import pytest

from app.fund_policy.china_adaptive_v1 import (
    allocation_at,
    parse_valuation_observations,
    quarterly_decisions,
)


def rows(count=72):
    result = []
    year, month = 2000, 1
    for index in range(count):
        result.append({
            "observation_date": f"{year:04d}-{month:02d}-01",
            "available_at": f"{year:04d}-{month:02d}-15",
            "earnings_yield": 0.04 + index * 0.0001,
        })
        month += 1
        if month == 13:
            year += 1
            month = 1
    return result


def test_future_valuation_cannot_change_earlier_allocation():
    original = parse_valuation_observations(rows())
    mutated_rows = deepcopy(rows())
    mutated_rows[-1]["earnings_yield"] = 0.99
    mutated = parse_valuation_observations(mutated_rows)
    first = allocation_at("2005-06-30", original, "NORMAL", minimum_prior_observations=60)
    second = allocation_at("2005-06-30", mutated, "NORMAL", minimum_prior_observations=60)
    assert first == second


def test_availability_date_is_enforced():
    data = rows(62)
    data[-1]["available_at"] = "2010-01-01"
    observations = parse_valuation_observations(data)
    result = allocation_at("2005-03-31", observations, "NORMAL", minimum_prior_observations=60)
    assert result["valuation_observation_date"] == data[-2]["observation_date"]


def test_risk_caps_apply_after_valuation_bucket():
    observations = parse_valuation_observations(rows())
    normal = allocation_at("2006-01-31", observations, "NORMAL", minimum_prior_observations=60)
    adverse = allocation_at("2006-01-31", observations, "ADVERSE", minimum_prior_observations=60)
    severe = allocation_at("2006-01-31", observations, "SEVERE", minimum_prior_observations=60)
    assert normal["dose"] == 0.05
    assert adverse["dose"] == 0.025
    assert severe["dose"] == 0.0


def test_insufficient_history_abstains_instead_of_backfilling():
    observations = parse_valuation_observations(rows(24))
    result = allocation_at("2002-01-31", observations, "NORMAL")
    assert result["status"] == "INSUFFICIENT_HISTORY"
    assert result["dose"] is None


def test_rejects_semantically_invalid_or_reordered_rows():
    bad = rows(3)
    bad[1]["available_at"] = "1999-01-01"
    with pytest.raises(ValueError, match="precedes"):
        parse_valuation_observations(bad)
    with pytest.raises(ValueError, match="strictly ordered"):
        parse_valuation_observations(list(reversed(rows(3))))


def test_quarterly_schedule_and_declared_risk_state_are_mandatory():
    observations = parse_valuation_observations(rows())
    dates = ["2005-04-30", "2005-07-31"]
    states = {date: "NORMAL" for date in dates}
    assert len(quarterly_decisions(dates, observations, states, minimum_prior_observations=60)) == 2
    with pytest.raises(ValueError, match="quarterly"):
        quarterly_decisions(["2005-04-30", "2005-08-31"], observations, states)
    with pytest.raises(ValueError, match="risk_state"):
        quarterly_decisions(dates, observations, {dates[0]: "NORMAL"})
