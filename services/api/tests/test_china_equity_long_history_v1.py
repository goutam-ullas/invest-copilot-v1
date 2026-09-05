import pytest

from app.fund_policy.china_equity_long_history_v1 import (
    block_bootstrap_annualized_mean_difference,
    fixed_china_equity_returns,
    performance_metrics,
    portfolio_returns,
    rolling_compound,
)


def _load_runner():
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    path = Path(__file__).parents[1] / "scripts/run_china_equity_long_history_v1.py"
    spec = spec_from_file_location("run_china_equity_long_history_v1", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixed_china_controls_are_exact_endpoints():
    china = [0.10, -0.10]
    ex_china = [0.02, 0.03]
    assert fixed_china_equity_returns(china, ex_china, 0) == ex_china
    assert fixed_china_equity_returns(china, ex_china, 1) == china
    assert fixed_china_equity_returns(china, ex_china, 0.25) == pytest.approx([0.04, -0.0025])


def test_portfolio_freezes_non_equity_sleeves():
    result = portfolio_returns(
        [0.10, -0.10],
        {"cash": [0.01, 0.01]},
        {"global_equity": 0.6, "cash": 0.4},
    )
    assert result == pytest.approx([0.064, -0.056])


def test_rolling_compound_and_metrics_report_power():
    returns = [0.01] * 120
    outcomes = rolling_compound(returns, 12)
    assert len(outcomes) == 109
    metrics = performance_metrics(returns, [0.001] * 120, [0.002] * 120)
    assert metrics["rolling_outcomes"]["10y"]["overlapping_windows"] == 1
    assert metrics["rolling_outcomes"]["10y"]["approximate_independent_windows"] == 1
    assert metrics["real_rolling_outcomes"]["10y"]["overlapping_windows"] == 1


def test_invalid_weight_and_short_history_fail_closed():
    with pytest.raises(ValueError):
        fixed_china_equity_returns([0.1], [0.1], 1.1)
    with pytest.raises(ValueError):
        performance_metrics([0.01] * 12)


def test_stress_window_rejects_partial_history():
    import pandas as pd
    runner = _load_runner()
    partial = pd.Series([0.10, 0.10], index=["2009-02", "2009-03"])
    result = runner.compound(partial, "2007-10", "2009-03")
    assert result["complete_window"] is False
    assert result["cumulative_return"] is None


def test_paired_block_bootstrap_is_deterministic_and_directional():
    control = [0.01, -0.01] * 18
    candidate = [value + 0.001 for value in control]
    first = block_bootstrap_annualized_mean_difference(candidate, control, resamples=199, seed=7)
    second = block_bootstrap_annualized_mean_difference(candidate, control, resamples=199, seed=7)
    assert first == second
    assert first["p05"] == pytest.approx(0.012)
    assert first["p95"] == pytest.approx(0.012)
