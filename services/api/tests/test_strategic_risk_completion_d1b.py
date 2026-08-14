from __future__ import annotations

import time
from types import SimpleNamespace

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_risk_completion_d1a as d1a
from app.fund_policy import strategic_risk_completion_d1b as d1b


def matrices(variants: int = 3, months: int = 24):
    base = np.linspace(-0.04, 0.05, months)
    returns = np.vstack([base + offset for offset in np.linspace(-0.005, 0.005, variants)])
    turnover = np.abs(returns) / 2
    costs = turnover * 0.001
    return returns, turnover, costs


def test_stationary_indices_are_exact_and_reproducible():
    first = d1b.stationary_indices(12, 6, 3)
    second = d1b.stationary_indices(12, 6, 3)
    assert np.array_equal(first, second)
    assert first.tolist() == [
        [5, 3, 4, 5, 6, 7, 8, 9, 10, 0, 1, 2],
        [11, 0, 5, 6, 7, 1, 2, 1, 2, 3, 4, 5],
        [1, 2, 3, 4, 10, 8, 9, 10, 11, 0, 2, 3],
    ]


def test_fractional_expected_shortfall_matches_canonical_tail():
    returns = np.arange(1, 168, dtype=np.float64) / 10_000
    returns[:9] *= -1
    values = d1b.metric_values(returns[None, :], np.zeros((1, 167)), np.zeros((1, 167)))
    ordered = np.sort(returns)
    expected = -(ordered[:8].sum() + 0.35 * ordered[8]) / 8.35
    assert values["expected_shortfall_5pct"][0] == pytest.approx(expected)


def test_recovery_and_conservative_directions():
    returns = np.zeros((2, 24))
    returns[0, :2] = (-0.1, 1 / 9)
    returns[1, :2] = (0.1, -0.2)
    zeros = np.zeros_like(returns)
    values = d1b.metric_values(returns, zeros, zeros)
    assert values["longest_recovery_months"].tolist() == [2.0, 23.0]
    scores = d1b.conservative_scores(values)
    assert scores["pre_tax_nominal_geometric_return"] == min(values["pre_tax_nominal_geometric_return"])
    assert scores["maximum_drawdown_magnitude"] == max(values["maximum_drawdown_magnitude"])


def test_batched_and_unbatched_results_are_exact():
    returns, turnover, costs = matrices()
    indices = d1b.stationary_indices(returns.shape[1], 6, 20)
    observed_one, intervals_one = d1b.candidate_uncertainty(returns, turnover, costs, indices, batch_size=20)
    observed_many, intervals_many = d1b.candidate_uncertainty(returns, turnover, costs, indices, batch_size=4)
    assert observed_one == observed_many
    assert intervals_one == intervals_many


def test_metrics_match_canonical_runtime_and_d1a_recovery():
    returns, turnover, costs = matrices(variants=4, months=167)
    values = d1b.metric_values(returns, turnover, costs)
    for row in range(returns.shape[0]):
        canonical = runtime.nominal_metrics(returns[row], turnover[row], costs[row])
        for metric, expected in canonical.items():
            assert values[metric][row] == pytest.approx(expected, abs=1e-15)
        recovery = d1a.recovery_diagnostic(returns[row].tolist())
        assert values["longest_recovery_months"][row] == recovery["longest_recovery_months"]


def test_real_shape_synthetic_benchmark_is_bounded():
    returns, turnover, costs = matrices(variants=135, months=167)
    indices = d1b.stationary_indices(167, 6, 1_000)
    started = time.monotonic()
    observed, intervals = d1b.candidate_uncertainty(returns, turnover, costs, indices, batch_size=100)
    assert time.monotonic() - started < 5
    assert set(observed) == set(d1b.METRICS)
    assert set(intervals) == set(d1b.METRICS)


def test_top_level_reuses_indices_excludes_incomplete_and_builds_envelope(monkeypatch):
    origins = tuple(f"2020-{month:02d}" for month in range(1, 13)) + tuple(f"2021-{month:02d}" for month in range(1, 13))
    monkeypatch.setattr(d1b.ledger_api, "validate_ledger", lambda _ledger: None)
    monkeypatch.setattr(d1b.ledger_api, "CANDIDATE_IDS", ("complete", "incomplete"))
    monkeypatch.setattr(d1b.ledger_api, "ORIGINS", origins)
    monkeypatch.setattr(d1b.runtime, "CANONICAL_VARIANT_COUNT", 3)
    calls = []

    def fixed_indices(length, block, replications):
        calls.append((length, block, replications))
        return np.full((20, length), block, dtype=np.int64)

    observed = {metric: float(index) for index, metric in enumerate(d1b.METRICS)}

    def fixed_uncertainty(_returns, _turnovers, _costs, indices, *, batch_size):
        block = int(indices[0, 0])
        assert batch_size == d1b.BATCH_SIZE
        return observed, {metric: {"lower": float(block), "upper": float(block + 1)} for metric in d1b.METRICS}

    monkeypatch.setattr(d1b, "stationary_indices", fixed_indices)
    monkeypatch.setattr(d1b, "candidate_uncertainty", fixed_uncertainty)
    complete = {
        "completed_origin_count": len(origins),
        "fund_returns": ["0.010000000000"] * len(origins),
        "turnovers": ["0.001000000000"] * len(origins),
        "trading_costs": ["0.000100000000"] * len(origins),
    }
    incomplete = {**complete, "completed_origin_count": len(origins) - 1}
    ledger = SimpleNamespace(path_records=tuple([complete] * 3 + [incomplete] * 3))
    result = d1b.build_uncertainty(ledger)
    assert calls == [(24, block, d1b.REPLICATIONS) for block in d1b.BLOCK_LENGTHS]
    assert [row["candidate_id"] for row in result["candidate_results"]] == ["complete"]
    assert result["ineligible_candidates"] == [{"candidate_id": "incomplete", "reason": "incomplete_variant_paths"}]
    envelope = result["candidate_results"][0]["block_length_envelope"]
    assert all(value == {"lower": 6.0, "upper": 25.0} for value in envelope.values())
    assert result["portfolio_authority"] == "none"
    assert "variant_probabilities_unknown" in result["limitations"]
    assert "no_optimizer_rerun_or_leave_era_analysis" in result["limitations"]
