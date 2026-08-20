from __future__ import annotations

from datetime import date

import pytest

from app.fund_policy.d5_qv_custom_us_shadow import construct, resolve, summarize
from app.fund_policy.d5_qv_custom_us_shadow_data import _first_prices_on_or_after


def _scores(n=180):
    return {f"T{i:03d}": {"qv_score": float(i)} for i in range(n)}


def test_construct_freezes_top_fifty_equal_weight():
    result = construct(_scores())
    assert result is not None
    assert len(result["candidate"]) == 50
    assert set(result["candidate"]) == {f"T{i:03d}" for i in range(130, 180)}
    assert sum(result["candidate"].values()) == pytest.approx(1)


def test_resolve_fails_closed_on_fills_and_counts_outcomes():
    weights = construct(_scores())
    rows = {ticker: {"execution_eligible": True, "realized": 0.01, "outcome_status": "RESOLVED_FORWARD_MARK"} for ticker in _scores()}
    result = resolve(weights, rows)
    assert result["candidate_position_count"] == 50
    assert result["candidate_outcome_status_counts"] == {"RESOLVED_FORWARD_MARK": 50}
    for ticker in list(weights["candidate"])[:11]:
        rows[ticker]["execution_eligible"] = False
    assert resolve(weights, rows) is None


def test_summary_requires_sign_persistence_and_cost_survival():
    result = summarize([0.01] * 48, [0.001] * 48)
    assert result["falsification_passed"] is True
    assert result["annualized_active_return"] == pytest.approx(0.036)
    failed = summarize([0.01] * 24 + [-0.01] * 24, [0.0] * 48)
    assert failed["falsification_passed"] is False


def test_forward_query_uses_first_mark_on_or_after_horizon():
    class Result:
        @staticmethod
        def fetchall():
            return [("ABC", "2020-04-03", 12.5)]

    class Connection:
        def execute(self, statement, params):
            query = str(statement)
            assert "date >= :start" in query
            assert "ORDER BY ticker, date ASC" in query
            assert params == {"start": "2020-04-02", "end": "2020-04-17"}
            return Result()

    assert _first_prices_on_or_after(Connection(), date(2020, 4, 2)) == {
        "ABC": {"date": "2020-04-03", "closeadj": 12.5}
    }
