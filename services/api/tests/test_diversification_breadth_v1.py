import pandas as pd
import pytest

from app.fund_policy.diversification_breadth_v1 import (
    breadth_metrics,
    candidate_extension,
    downside_panel,
    rolling_effective_rank,
)


def test_uncorrelated_streams_have_full_effective_rank() -> None:
    frame = pd.DataFrame({
        "a": [1.0, -1.0, 1.0, -1.0],
        "b": [1.0, 1.0, -1.0, -1.0],
    })
    result = breadth_metrics(frame)
    assert result["average_off_diagonal_correlation"] == pytest.approx(0.0)
    assert result["equal_risk_effective_count"] == pytest.approx(2.0)
    assert result["eigenvalue_effective_rank"] == pytest.approx(2.0)


def test_duplicate_stream_does_not_add_effective_breadth() -> None:
    base = pd.DataFrame({
        "a": [1.0, -1.0, 1.0, -1.0],
        "b": [1.0, 1.0, -1.0, -1.0],
    })
    result = candidate_extension(base, base["a"].rename("duplicate"))
    assert result["after"]["nominal_streams"] == 3
    assert result["after"]["eigenvalue_effective_rank"] == pytest.approx(1.8)


def test_downside_and_rolling_are_bounded() -> None:
    frame = pd.DataFrame({
        "equity": list(range(10)),
        "bond": [1, 3, 2, 5, 4, 7, 6, 9, 8, 10],
    })
    assert len(downside_panel(frame, reference="equity")) == 2
    rolling = rolling_effective_rank(frame, window=4)
    assert rolling["rolling_windows"] == 7


def test_zero_volatility_fails_closed() -> None:
    with pytest.raises(ValueError):
        breadth_metrics(pd.DataFrame({"a": [1, 1, 1], "b": [1, 2, 3]}))
