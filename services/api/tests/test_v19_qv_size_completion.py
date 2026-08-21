import pytest

from app.fund_policy.v19_qv_size_completion import construct_arms, score_with_size, summarize_active


def _rows(count=90):
    return [
        {
            "ticker": f"T{i:03d}", "market_cap": i + 1,
            "momentum": i / count,
            "value_components": {"a": i, "b": i + 1},
            "quality_components": {"a": count - i, "b": count - i + 1},
        }
        for i in range(count)
    ]


def test_arm_construction_separates_size_and_qv():
    arms = construct_arms(score_with_size(_rows()))
    assert arms is not None
    assert len(arms["size_only"]) == 45
    assert len(arms["size_conditioned_qv"]) == 15
    assert set(arms["size_conditioned_qv"]) <= set(arms["size_only"])
    assert sum(arms["broad_equal"].values()) == pytest.approx(1)


def test_summary_requires_both_halves_and_cost_resilience():
    result = summarize_active([0.003] * 36, [0.1] * 36)
    assert result["falsification_passed"] is True
    failed = summarize_active([0.01] * 18 + [-0.01] * 18, [0] * 36)
    assert failed["falsification_passed"] is False
