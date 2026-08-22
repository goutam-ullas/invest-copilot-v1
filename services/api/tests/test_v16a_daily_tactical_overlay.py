from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.fund_policy import v16a_daily_tactical_overlay as subject


pytestmark = pytest.mark.unit


def _dates(count: int) -> list[date]:
    output, current = [], date(2000, 1, 3)
    while len(output) < count:
        if current.weekday() < 5:
            output.append(current)
        current += timedelta(days=1)
    return output


def test_signal_is_causal_and_warmup_is_cash():
    prices = [100 * (1.0004 ** index) for index in range(700)]
    original = subject.daily_hysteresis_signal(prices)
    attacked = list(prices)
    attacked[500:] = [value * 3 for value in attacked[500:]]
    changed = subject.daily_hysteresis_signal(attacked)

    assert original[:500] == changed[:500]
    assert original[: subject.WARMUP - 1] == [0] * (subject.WARMUP - 1)
    assert original[-1] == 1


def test_daily_decision_applies_on_next_eligible_day():
    dates = _dates(8)
    signal = [0, 1, 0, 1, 0, 1, 0, 1]
    positions = subject.sampled_positions(dates, signal, "DAILY")

    assert positions == [0, 0, 1, 0, 1, 0, 1, 0]


def test_weekly_and_monthly_only_change_after_period_end():
    dates = _dates(30)
    signal = [1] * len(dates)
    weekly = subject.sampled_positions(dates, signal, "WEEKLY")
    monthly = subject.sampled_positions(dates, signal, "MONTHLY")

    assert weekly[:5] == [0] * 5
    assert weekly[5] == 1
    january_end = max(index for index, value in enumerate(dates) if value.month == 1)
    assert monthly[: january_end + 1] == [0] * (january_end + 1)
    assert monthly[january_end + 1] == 1


def test_random_null_preserves_exposure_and_transition_count():
    positions = [0] * 7 + [1] * 4 + [0] * 3 + [1] * 9 + [0] * 2 + [1] * 5
    shuffled = subject.matched_random_positions(positions)

    assert sum(shuffled) == sum(positions)
    assert len(shuffled) == len(positions)
    assert sum(shuffled[i] != shuffled[i - 1] for i in range(1, len(shuffled))) == sum(
        positions[i] != positions[i - 1] for i in range(1, len(positions))
    )


def test_cost_charges_each_exposure_change_once():
    prices = [100, 101, 102, 103]
    cash = [0, 0, 0, 0]
    positions = [0, 1, 1, 0]
    _, costs, _ = subject.strategy_returns(prices, cash, positions, 10)

    assert costs == pytest.approx([0, 0.001, 0, 0.001])


def test_frequency_evaluation_reports_matched_controls():
    dates = _dates(900)
    prices = [100 * (1.0003 ** index) * (1 + 0.01 * ((index % 20) / 20)) for index in range(900)]
    cash = [0.00005] * 900

    result = subject.evaluate_frequency(dates, prices, cash, "MONTHLY")

    assert result["frequency"] == "MONTHLY"
    assert 0 <= result["matched_volatility_static_weight"] <= 1
    assert set(result) >= {"strategy", "buy_and_hold", "matched_random", "matched_volatility_static"}


def test_matched_volatility_control_accounts_for_cash_covariance():
    asset = [0.01, -0.008, 0.006, -0.004] * 100
    cash = [0.0001, 0.0002, 0.0001, 0.0002] * 100
    target = 0.06

    returns, weight = subject.matched_volatility_control(asset, cash, target)

    assert 0 <= weight <= 1
    assert subject.metrics(returns, cash)["annualized_volatility"] == pytest.approx(target, abs=1e-10)


def test_invalid_or_short_panels_fail_closed():
    with pytest.raises(ValueError, match="insufficient"):
        subject.validate_panel(_dates(100), [100.0] * 100, [0.0] * 100)
    with pytest.raises(ValueError, match="strictly increasing"):
        dates = _dates(300)
        dates[20] = dates[19]
        subject.validate_panel(dates, [100.0] * 300, [0.0] * 300)


def test_cash_alignment_uses_latest_prior_level_without_lookahead():
    asset_dates = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)]
    cash_dates = [date(2026, 1, 2), date(2026, 1, 6)]

    returns = subject.align_cash_returns(asset_dates, cash_dates, [100.0, 101.0])

    assert returns == pytest.approx([0.0, 0.0, 0.01])


def test_cash_alignment_rejects_stale_levels():
    with pytest.raises(ValueError, match="no timely cash level"):
        subject.align_cash_returns([date(2026, 2, 1)], [date(2026, 1, 1)], [100.0])


def test_stress_gate_requires_downside_improvement_without_large_return_shortfall():
    buy = {"cumulative_return": -0.10, "maximum_drawdown": -0.20, "expected_shortfall_5pct": -0.02}
    candidate = {"cumulative_return": -0.08, "maximum_drawdown": -0.16, "expected_shortfall_5pct": -0.018}

    passed, details = subject.stress_pass(candidate, buy)

    assert passed
    assert details["drawdown_improvement"] == pytest.approx(0.20)


def test_holm_adjusts_all_claims_and_blocked_claims_remain_one():
    adjusted = subject.holm_adjust({"bond_daily": 0.005, "bond_weekly": 0.02, "bond_monthly": 0.5,
                                    "equity_daily": 1.0, "equity_weekly": 1.0, "equity_monthly": 1.0})

    assert adjusted["bond_daily"] == pytest.approx(0.03)
    assert adjusted["equity_daily"] == 1.0


def test_sign_flip_and_annual_blocks_are_deterministic():
    dates = _dates(252 * 10)
    candidate = [0.001] * len(dates)
    baseline = [0.0] * len(dates)
    blocks = subject.annual_log_differences(dates, candidate, baseline)

    assert len(blocks) >= 9
    assert subject.sign_flip_pvalue(blocks, 42, trials=2_000) == subject.sign_flip_pvalue(
        blocks, 42, trials=2_000
    )
