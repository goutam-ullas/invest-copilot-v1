"""Conditional block-bootstrap sensitivity for the strategic ledger."""

from __future__ import annotations

import hashlib
import math
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api


LEDGER_SHA256 = "43c340273778796e5c46add34bf86a93899972bf4d8356745b6898db87c7e4b3"
BLOCK_LENGTHS = (6, 12, 24)
REPLICATIONS = 10_000
BATCH_SIZE = 100
METRICS = (
    "pre_tax_nominal_geometric_return",
    "annualized_volatility",
    "maximum_drawdown_magnitude",
    "expected_shortfall_5pct",
    "longest_recovery_months",
    "annualized_turnover",
    "annualized_trading_cost",
)
MAXIMIZE = {"pre_tax_nominal_geometric_return"}


class StrategicRiskUncertaintyError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicRiskUncertaintyError(message)


def bootstrap_seed(block_length: int) -> int:
    material = f"D1B|{LEDGER_SHA256}|{block_length}".encode("ascii")
    return int(hashlib.sha256(material).hexdigest()[:16], 16)


def stationary_indices(length: int, block_length: int, replications: int) -> np.ndarray:
    _require(length > 1 and block_length in BLOCK_LENGTHS and replications > 0, "bootstrap arguments differ")
    rng = np.random.Generator(np.random.PCG64(bootstrap_seed(block_length)))
    result = np.empty((replications, length), dtype=np.int64)
    restart_probability = 1 / block_length
    for replication in range(replications):
        current = 0
        for position in range(length):
            restart = bool(rng.random() < restart_probability)
            if position == 0 or restart:
                current = int(rng.integers(0, length))
            else:
                current = (current + 1) % length
            result[replication, position] = current
    return result


def _fractional_expected_shortfall(sample: np.ndarray) -> np.ndarray:
    length = sample.shape[-1]
    q = 0.05 * length
    whole = math.floor(q)
    fraction = q - whole
    _require(whole > 0 and whole < length, "expected-shortfall sample length differs")
    partitioned = np.partition(sample, whole, axis=-1)
    tail_sum = partitioned[..., :whole].sum(axis=-1) + fraction * partitioned[..., whole]
    return -(tail_sum / q)


def _recovery_months(sample: np.ndarray) -> np.ndarray:
    rows, length = sample.shape
    wealth = np.cumprod(1 + sample, axis=1)
    running_peak = np.ones(rows, dtype=np.float64)
    start = np.full(rows, -1, dtype=np.int64)
    longest = np.zeros(rows, dtype=np.int64)
    for position in range(length):
        value = wealth[:, position]
        recovered = value >= running_peak
        active = recovered & (start >= 0)
        longest[active] = np.maximum(longest[active], position + 1 - start[active])
        start[active] = -1
        running_peak[recovered] = value[recovered]
        newly_underwater = (~recovered) & (start < 0)
        start[newly_underwater] = position
    active = start >= 0
    longest[active] = np.maximum(longest[active], length - start[active])
    return longest.astype(np.float64)


def metric_values(returns: np.ndarray, turnovers: np.ndarray, costs: np.ndarray) -> dict[str, np.ndarray]:
    _require(returns.ndim == 2 and returns.shape == turnovers.shape == costs.shape, "metric matrix shape differs")
    _require(returns.shape[1] > 1 and np.isfinite(returns).all() and (returns > -1).all(), "return matrix differs")
    _require(np.isfinite(turnovers).all() and np.isfinite(costs).all() and (turnovers >= 0).all() and (costs >= 0).all(), "cost matrix differs")
    wealth = np.cumprod(1 + returns, axis=1)
    peaks = np.maximum.accumulate(np.concatenate((np.ones((returns.shape[0], 1)), wealth), axis=1), axis=1)
    return {
        "pre_tax_nominal_geometric_return": np.exp(np.log1p(returns).sum(axis=1) * (12 / returns.shape[1])) - 1,
        "annualized_volatility": np.std(returns, axis=1, ddof=1) * math.sqrt(12),
        "maximum_drawdown_magnitude": np.max(1 - wealth / peaks[:, 1:], axis=1),
        "expected_shortfall_5pct": _fractional_expected_shortfall(returns),
        "longest_recovery_months": _recovery_months(returns),
        "annualized_turnover": 12 * turnovers.mean(axis=1),
        "annualized_trading_cost": 12 * costs.mean(axis=1),
    }


def conservative_scores(values: Mapping[str, np.ndarray]) -> dict[str, float]:
    _require(set(values) == set(METRICS), "metric set differs")
    result = {}
    for metric in METRICS:
        array = values[metric]
        _require(array.ndim == 1 and array.size > 0 and np.isfinite(array).all(), "metric values differ")
        result[metric] = float(np.min(array) if metric in MAXIMIZE else np.max(array))
    return result


def candidate_uncertainty(
    returns: np.ndarray,
    turnovers: np.ndarray,
    costs: np.ndarray,
    indices: np.ndarray,
    *,
    batch_size: int,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    _require(returns.ndim == 2 and returns.shape == turnovers.shape == costs.shape, "candidate matrix shape differs")
    _require(indices.ndim == 2 and indices.shape[1] == returns.shape[1], "bootstrap index shape differs")
    _require(batch_size > 0, "batch size differs")
    observed = conservative_scores(metric_values(returns, turnovers, costs))
    replication_scores = {metric: [] for metric in METRICS}
    for start in range(0, indices.shape[0], batch_size):
        batch_indices = indices[start:start + batch_size]
        batch = batch_indices.shape[0]
        shape = (returns.shape[0] * batch, returns.shape[1])
        values = metric_values(
            returns[:, batch_indices].reshape(shape),
            turnovers[:, batch_indices].reshape(shape),
            costs[:, batch_indices].reshape(shape),
        )
        for metric in METRICS:
            matrix = values[metric].reshape(returns.shape[0], batch)
            aggregate = np.min(matrix, axis=0) if metric in MAXIMIZE else np.max(matrix, axis=0)
            replication_scores[metric].append(aggregate)
    intervals = {}
    for metric in METRICS:
        samples = np.concatenate(replication_scores[metric])
        _require(samples.shape == (indices.shape[0],) and np.isfinite(samples).all(), "bootstrap metric samples differ")
        lower, upper = np.quantile(samples, (0.05, 0.95), method="linear")
        intervals[metric] = {"lower": float(lower), "upper": float(upper)}
    return observed, intervals


def _candidate_arrays(paths: Sequence[Mapping[str, Any]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    returns = np.asarray([[float(value) for value in path["fund_returns"]] for path in paths], dtype=np.float64)
    turnovers = np.asarray([[float(value) for value in path["turnovers"]] for path in paths], dtype=np.float64)
    costs = np.asarray([[float(value) for value in path["trading_costs"]] for path in paths], dtype=np.float64)
    _require(returns.shape == (runtime.CANONICAL_VARIANT_COUNT, len(ledger_api.ORIGINS)), "candidate array dimensions differ")
    return returns, turnovers, costs


def build_uncertainty(ledger: ledger_api.StaticOptimizerLedgerV2) -> dict[str, Any]:
    ledger_api.validate_ledger(ledger)
    index_sets = {block: stationary_indices(len(ledger_api.ORIGINS), block, REPLICATIONS) for block in BLOCK_LENGTHS}
    candidates = []
    ineligible = []
    for candidate_index, candidate_id in enumerate(ledger_api.CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        paths = ledger.path_records[start:start + runtime.CANONICAL_VARIANT_COUNT]
        if any(path["completed_origin_count"] != len(ledger_api.ORIGINS) for path in paths):
            ineligible.append({"candidate_id": candidate_id, "reason": "incomplete_variant_paths"})
            continue
        returns, turnovers, costs = _candidate_arrays(paths)
        observed = None
        blocks = []
        for block in BLOCK_LENGTHS:
            block_observed, intervals = candidate_uncertainty(returns, turnovers, costs, index_sets[block], batch_size=BATCH_SIZE)
            if observed is None:
                observed = block_observed
            else:
                _require(observed == block_observed, "observed metric changed across block lengths")
            blocks.append({"block_length_months": block, "intervals": intervals})
        envelope = {
            metric: {
                "lower": min(row["intervals"][metric]["lower"] for row in blocks),
                "upper": max(row["intervals"][metric]["upper"] for row in blocks),
            }
            for metric in METRICS
        }
        candidates.append({
            "candidate_id": candidate_id,
            "variant_count": runtime.CANONICAL_VARIANT_COUNT,
            "observed_conservative_scores": observed,
            "block_sensitivities": blocks,
            "block_length_envelope": envelope,
        })
    _require(bool(candidates), "eligible candidate universe is empty")
    return {
        "schema_version": "1.0",
        "status": "research_only_d1b_conditional_sensitivity",
        "method": {
            "bootstrap": "stationary_circular_common_indices",
            "block_lengths_months": list(BLOCK_LENGTHS),
            "replications_per_block_length": REPLICATIONS,
            "batch_size": BATCH_SIZE,
            "quantiles": [0.05, 0.95],
            "numpy_version": np.__version__,
        },
        "candidate_results": candidates,
        "ineligible_candidates": ineligible,
        "limitations": [
            "conditional_historical_sensitivity_not_confidence_or_prediction_intervals",
            "no_forward_probability_failure_probability_ranking_or_Pareto_recomputation",
            "fixed_candidate_rules_proxy_universe_and_135_variants",
            "no_strategy_selection_parameter_regime_or_future_persistence_uncertainty",
            "variant_probabilities_unknown",
            "no_optimizer_rerun_or_leave_era_analysis",
            "no_real_return_tax_cash_hurdle_instrument_or_transition_evidence",
        ],
        "portfolio_authority": "none",
    }


__all__ = (
    "BATCH_SIZE",
    "BLOCK_LENGTHS",
    "LEDGER_SHA256",
    "METRICS",
    "REPLICATIONS",
    "StrategicRiskUncertaintyError",
    "bootstrap_seed",
    "build_uncertainty",
    "candidate_uncertainty",
    "conservative_scores",
    "metric_values",
    "stationary_indices",
)
