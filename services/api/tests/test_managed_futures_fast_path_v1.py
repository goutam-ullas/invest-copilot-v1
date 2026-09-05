import pytest

from app.fund_policy.managed_futures_fast_path_v1 import fast_path_disposition, live_history_fitness


def test_history_fitness_is_conservative():
    assert live_history_fitness(0, 0) == "NO_LIVE_HISTORY"
    assert live_history_fitness(56, 80) == "INSUFFICIENT_LIVE_HISTORY"
    assert live_history_fitness(299, 475) == "PRELIMINARY_ONE_YEAR_LIVE_HISTORY"
    assert live_history_fitness(800, 1200) == "MULTIYEAR_LIVE_HISTORY"


def test_negative_prior_requires_independent_falsification():
    result = fast_path_disposition(
        prior_mechanism_gate_passed=False,
        products=({"history_fitness": "PRELIMINARY_ONE_YEAR_LIVE_HISTORY"},),
        independent_mechanism_sources=3,
    )
    assert result["strategy_mechanism_status"].startswith("PRIOR_STRICT_GATE_NEGATIVE")
    assert result["recommended_action"].startswith("RUN_ONE_BOUNDED")
    assert result["selection_allowed"] is False


def test_negative_counts_rejected():
    with pytest.raises(ValueError):
        live_history_fitness(-1, 0)
