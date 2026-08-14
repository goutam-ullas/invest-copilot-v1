from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.fund_policy import active_overlay_executor_v1 as policy


ANCHOR = {
    "global_public_equity": 0.30,
    "eur_high_quality_nominal_bonds": 0.25,
    "global_inflation_linked_bonds_eur_hedged": 0.15,
    "gold": 0.10,
    "broad_commodities": 0.05,
    "eur_cash_and_short_sovereigns": 0.15,
}


def _month_ends(count: int, start_year: int = 2024, start_month: int = 1):
    values = []
    year, month = start_year, start_month
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
    return values


def _observations(equity_returns):
    rows = []
    for index, month_end in enumerate(_month_ends(len(equity_returns))):
        alternating = 0.006 if index % 2 == 0 else -0.004
        returns = {
            "global_public_equity": equity_returns[index],
            "eur_high_quality_nominal_bonds": alternating,
            "global_inflation_linked_bonds_eur_hedged": alternating * 0.8,
            "gold": -alternating * 0.7,
            "broad_commodities": alternating * 1.2,
            "eur_cash_and_short_sovereigns": 0.001,
        }
        rows.append(policy.MonthlyInput(month_end, datetime.combine(month_end, datetime.min.time(), timezone.utc), returns))
    return rows


def test_repository_prereg_is_exact_results_blind_and_has_no_authority():
    assert policy.load_and_validate() == {
        "valid": True,
        "results_blind": True,
        "comparator": policy.COMPARATOR_NAME,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_3_6_12_formula_and_zero_state():
    assert policy.horizon_total_return([0.10, -0.10, 0.0], 3) == pytest.approx(-0.01)
    assert policy.trend_score([0.0] * 12) == 0.0
    assert policy.trend_score([0.01] * 12) == 1.0


def test_two_month_hysteresis_requires_consecutive_confirmation_and_resets():
    assert policy.advance_hysteresis("full", None, 0, "half") == ("full", "half", 1)
    assert policy.advance_hysteresis("full", "half", 1, "full") == ("full", None, 0)
    assert policy.advance_hysteresis("full", "half", 1, "half") == ("half", None, 0)


def test_executor_switches_after_two_signals_matches_risk_and_uses_residual_cash():
    result = policy.execute(_observations([0.02] * 6 + [-0.08] * 10), ANCHOR)
    assert result.valid
    assert len(result.events) == 5
    assert result.events[0].active_states["global_public_equity"] == "full"
    assert result.events[1].active_states["global_public_equity"] == "half"
    for event in result.events:
        assert sum(event.active_target.values()) == pytest.approx(1.0)
        assert sum(event.comparator_target.values()) == pytest.approx(1.0)
        assert min(event.active_target.values()) >= 0.0
        assert min(event.comparator_target.values()) >= 0.0
        assert event.active_scale * event.active_estimated_volatility == pytest.approx(event.common_target_volatility, abs=1e-12)
        assert event.comparator_scale * event.comparator_estimated_volatility == pytest.approx(event.common_target_volatility, abs=1e-12)
        assert event.active_cost == pytest.approx(event.active_turnover * 0.003)
        assert event.comparator_cost == pytest.approx(event.comparator_turnover * 0.003)
    switched = result.events[1]
    assert switched.active_target[policy.CASH] == pytest.approx(1.0 - sum(switched.active_target[s] for s in policy.RISKY))


def test_first_execution_is_next_target2_day_and_never_publication_day():
    # New Year's Day is closed, so 2 January is the first eligible day.
    result = policy.execute(_observations([0.01, -0.01] * 8), ANCHOR)
    assert result.events[0].signal_month_end == date(2024, 12, 31)
    assert result.events[0].execution_date == date(2025, 1, 2)
    assert result.events[0].execution_date > result.events[0].signal_month_end


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda rows: rows.__setitem__(1, rows[0]), "duplicate_month"),
        (lambda rows: rows[2].eur_total_returns.pop("gold"), "sleeve_set_mismatch"),
        (lambda rows: rows[2].eur_total_returns.__setitem__("gold", None), "missing_or_nonfinite_return"),
        (lambda rows: rows[2].eur_total_returns.__setitem__("gold", float("nan")), "missing_or_nonfinite_return"),
        (lambda rows: rows[2].eur_total_returns.__setitem__("gold", -1.0), "return_not_greater_than_minus_one"),
        (lambda rows: object.__setattr__(rows[2], "published_at", datetime(2024, 4, 1, tzinfo=timezone.utc)), "publication_after_cutoff"),
    ],
)
def test_failures_are_ledgered_and_invalidate_the_whole_pair(mutate, code):
    rows = _observations([0.01] * 14)
    mutate(rows)
    result = policy.execute(rows, ANCHOR)
    assert not result.valid
    assert result.events == ()
    assert code in {failure.code for failure in result.failures}


def test_turnover_includes_cash_and_cost_is_charged_to_each_leg():
    cash = {sleeve: (1.0 if sleeve == policy.CASH else 0.0) for sleeve in policy.SLEEVES}
    turnover, cost = policy.turnover_and_cost(cash, ANCHOR)
    assert turnover == pytest.approx(0.85)
    assert cost == pytest.approx(0.00255)
    assert policy.net_return_after_cost(0.02, cost) == pytest.approx((1.0 - cost) * 1.02 - 1.0)


def test_zero_volatility_sends_both_matched_books_to_cash():
    # Make every sleeve equal to cash to exercise the exact zero-volatility branch.
    rows = _observations([0.001] * 14)
    rows = [policy.MonthlyInput(row.month_end, row.published_at, {s: 0.001 for s in policy.SLEEVES}) for row in rows]
    event = policy.execute(rows, ANCHOR).events[-1]
    assert event.common_target_volatility == 0.0
    assert event.active_target[policy.CASH] == 1.0
    assert event.comparator_target[policy.CASH] == 1.0
