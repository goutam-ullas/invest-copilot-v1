"""Pure D1-V6 observed-risk and conditional-bootstrap research kernel."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import v6_modern_seven_point as ledger_api


PREDECESSOR_D1A_PREREG_SHA256 = "ea7bb43597147feeddfdbf8ae1dfe65be59dc45cbcbd133694c4242693bf086e"
PREDECESSOR_D1B_PREREG_SHA256 = "f9a69ff3055f00cdaae01e21d9483ed4b3b873a1ba2be695a408cdb2713242b1"
FIXED_STRESS_CONTRACT_SHA256 = "f2f6bbcbd35efd9b8a8656c69ae4668321f9e239a09f116cdc5aabdadae8dd19"
VARIANT_COUNT = 135
BLOCK_LENGTHS = (6, 12, 24)
REPLICATIONS = 10_000
BATCH_SIZE = 100
SLEEVE_ORDER = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
SCENARIO_IDS = (
    "global_equity_crash",
    "inflation_rate_shock",
    "stagflation",
    "liquidity_crisis",
)
FIXED_SHOCKS = {
    "global_equity_crash": (-0.40, 0.08, 0.04, 0.00, -0.20, 0.00),
    "inflation_rate_shock": (-0.20, -0.15, -0.08, 0.10, 0.20, 0.00),
    "stagflation": (-0.25, -0.12, 0.00, 0.12, 0.20, 0.00),
    "liquidity_crisis": (-0.35, 0.05, -0.05, -0.05, -0.20, 0.00),
}
REFERENCE_LINES = (-0.10, -0.20, -0.30, -0.40)
WINDOWS = {
    "pandemic": ("2020-02", "2020-04"),
    "inflation_rate_shock": ("2021-01", "2022-10"),
}
METRICS = (
    "pre_tax_nominal_geometric_return",
    "annualized_volatility",
    "maximum_drawdown_magnitude",
    "expected_shortfall_5pct",
    "longest_recovery_months",
    "annualized_turnover",
    "annualized_trading_cost",
)
MAXIMIZE = frozenset({"pre_tax_nominal_geometric_return"})
SUMMARY_QUANTILES = (
    ("p05", 0.05),
    ("p25", 0.25),
    ("median", 0.50),
    ("p75", 0.75),
    ("p95", 0.95),
)
_SHA256 = re.compile(r"[0-9a-f]{64}")


class D1V6ModernRiskError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise D1V6ModernRiskError(message)


def _path_value(path: object, name: str) -> Any:
    if isinstance(path, Mapping):
        _require(name in path, f"path {name} is absent")
        return path[name]
    _require(hasattr(path, name), f"path {name} is absent")
    return getattr(path, name)


def _numeric_array(values: Sequence[object], name: str) -> np.ndarray:
    _require(not isinstance(values, (str, bytes)), f"{name} differs")
    try:
        array = np.asarray([float(value) for value in values], dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise D1V6ModernRiskError(f"{name} differs") from exc
    _require(array.ndim == 1 and bool(np.isfinite(array).all()), f"{name} differs")
    return array


def distribution_summary(values: Sequence[float] | np.ndarray) -> dict[str, float | int]:
    array = np.asarray(values, dtype=np.float64)
    _require(array.ndim == 1 and array.size > 0 and bool(np.isfinite(array).all()), "distribution values differ")
    result: dict[str, float | int] = {
        "count": int(array.size),
        "minimum": float(np.min(array)),
    }
    for label, quantile in SUMMARY_QUANTILES:
        result[label] = float(np.quantile(array, quantile, method="linear"))
    result["maximum"] = float(np.max(array))
    return result


def recovery_diagnostic(returns: Sequence[float]) -> dict[str, int | bool]:
    _require(bool(returns), "recovery path is empty")
    wealth = 1.0
    peak = 1.0
    underwater_start: int | None = None
    longest = 0
    for month, value in enumerate(returns, start=1):
        _require(math.isfinite(value) and value > -1.0, "recovery return differs")
        wealth *= 1.0 + value
        if wealth >= peak:
            if underwater_start is not None:
                longest = max(longest, month - underwater_start)
                underwater_start = None
            peak = wealth
        elif underwater_start is None:
            underwater_start = month - 1
    terminal_months = 0 if underwater_start is None else len(returns) - underwater_start
    return {
        "longest_recovery_months": max(longest, terminal_months),
        "terminal_censored": underwater_start is not None,
        "terminal_underwater_months": terminal_months,
    }


def _fractional_expected_shortfall(sample: np.ndarray) -> np.ndarray:
    length = sample.shape[-1]
    tail_size = 0.05 * length
    whole = math.floor(tail_size)
    fraction = tail_size - whole
    _require(whole > 0 and whole < length, "expected-shortfall sample length differs")
    partitioned = np.partition(sample, whole, axis=-1)
    tail_sum = partitioned[..., :whole].sum(axis=-1) + fraction * partitioned[..., whole]
    return -(tail_sum / tail_size)


def _recovery_months(sample: np.ndarray) -> np.ndarray:
    rows, length = sample.shape
    wealth = np.cumprod(1.0 + sample, axis=1)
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
    _require(returns.shape[1] > 1 and bool(np.isfinite(returns).all()) and bool((returns > -1.0).all()), "return matrix differs")
    _require(
        bool(np.isfinite(turnovers).all())
        and bool(np.isfinite(costs).all())
        and bool((turnovers >= 0.0).all())
        and bool((costs >= 0.0).all()),
        "cost matrix differs",
    )
    wealth = np.cumprod(1.0 + returns, axis=1)
    peaks = np.maximum.accumulate(np.concatenate((np.ones((returns.shape[0], 1)), wealth), axis=1), axis=1)
    return {
        "pre_tax_nominal_geometric_return": np.exp(np.log1p(returns).sum(axis=1) * (12.0 / returns.shape[1])) - 1.0,
        "annualized_volatility": np.std(returns, axis=1, ddof=1) * math.sqrt(12.0),
        "maximum_drawdown_magnitude": np.max(1.0 - wealth / peaks[:, 1:], axis=1),
        "expected_shortfall_5pct": _fractional_expected_shortfall(returns),
        "longest_recovery_months": _recovery_months(returns),
        "annualized_turnover": 12.0 * turnovers.mean(axis=1),
        "annualized_trading_cost": 12.0 * costs.mean(axis=1),
    }


def conservative_scores(values: Mapping[str, np.ndarray]) -> dict[str, float]:
    _require(tuple(values) == METRICS, "metric set or order differs")
    output: dict[str, float] = {}
    for metric in METRICS:
        array = np.asarray(values[metric], dtype=np.float64)
        _require(array.ndim == 1 and array.size == VARIANT_COUNT and bool(np.isfinite(array).all()), "metric values differ")
        output[metric] = float(np.min(array) if metric in MAXIMIZE else np.max(array))
    return output


def bootstrap_seed(ledger_sha256: str, block_length: int) -> int:
    _require(isinstance(ledger_sha256, str) and _SHA256.fullmatch(ledger_sha256) is not None, "ledger SHA-256 differs")
    _require(block_length in BLOCK_LENGTHS, "block length differs")
    material = f"D1-V6|{ledger_sha256}|{block_length}".encode("ascii")
    return int(hashlib.sha256(material).hexdigest()[:16], 16)


def stationary_indices(length: int, block_length: int, replications: int, ledger_sha256: str) -> np.ndarray:
    _require(length > 1 and block_length in BLOCK_LENGTHS and replications > 0, "bootstrap arguments differ")
    rng = np.random.Generator(np.random.PCG64(bootstrap_seed(ledger_sha256, block_length)))
    result = np.empty((replications, length), dtype=np.int64)
    restart_probability = 1.0 / block_length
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


def bootstrap_sensitivity(
    returns: np.ndarray,
    turnovers: np.ndarray,
    costs: np.ndarray,
    indices: np.ndarray,
    *,
    batch_size: int = BATCH_SIZE,
) -> dict[str, dict[str, dict[str, float]]]:
    _require(returns.shape == (VARIANT_COUNT, indices.shape[1]) and returns.shape == turnovers.shape == costs.shape, "bootstrap matrix shape differs")
    _require(indices.ndim == 2 and indices.shape[0] > 0 and batch_size > 0, "bootstrap index shape differs")
    medians = {metric: [] for metric in METRICS}
    conservative = {metric: [] for metric in METRICS}
    for start in range(0, indices.shape[0], batch_size):
        selected = indices[start:start + batch_size]
        batch = selected.shape[0]
        shape = (VARIANT_COUNT * batch, returns.shape[1])
        values = metric_values(
            returns[:, selected].reshape(shape),
            turnovers[:, selected].reshape(shape),
            costs[:, selected].reshape(shape),
        )
        for metric in METRICS:
            matrix = values[metric].reshape(VARIANT_COUNT, batch)
            medians[metric].append(np.median(matrix, axis=0))
            reduction = np.min(matrix, axis=0) if metric in MAXIMIZE else np.max(matrix, axis=0)
            conservative[metric].append(reduction)
    output: dict[str, dict[str, dict[str, float]]] = {}
    for metric in METRICS:
        output[metric] = {}
        for label, pieces in (("variant_median", medians[metric]), ("conservative_reduction", conservative[metric])):
            samples = np.concatenate(pieces)
            _require(samples.shape == (indices.shape[0],) and bool(np.isfinite(samples).all()), "bootstrap samples differ")
            lower, upper = np.quantile(samples, (0.05, 0.95), method="linear")
            output[metric][label] = {"lower": float(lower), "upper": float(upper)}
    return output


def _path_arrays(paths: Sequence[object], origins: Sequence[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    arrays = []
    for field in ("fund_returns", "turnovers", "trading_costs"):
        rows = [_numeric_array(_path_value(path, field), field) for path in paths]
        _require(all(row.size == len(origins) for row in rows), f"{field} path length differs")
        arrays.append(np.vstack(rows))
    return arrays[0], arrays[1], arrays[2]


def _reference_rates(values: np.ndarray) -> list[dict[str, float | int]]:
    return [
        {
            "signed_return_line": line,
            "count_less_than_or_equal": int(np.count_nonzero(values <= line)),
            "share_less_than_or_equal": float(np.count_nonzero(values <= line) / values.size),
        }
        for line in REFERENCE_LINES
    ]


def _observed_point(paths: Sequence[object], origins: Sequence[str], sleeve_order: Sequence[str]) -> dict[str, Any]:
    returns, turnovers, costs = _path_arrays(paths, origins)
    values = metric_values(returns, turnovers, costs)
    observed = {metric: distribution_summary(values[metric]) for metric in METRICS}
    variant_rows = [
        {
            "variant_id": _path_value(path, "variant_id"),
            "metrics": {metric: float(values[metric][index]) for metric in METRICS},
            "fixed_signed_shocks": {},
            "historical_windows": {},
        }
        for index, path in enumerate(paths)
    ]
    stresses: dict[str, Any] = {}
    for scenario_id in SCENARIO_IDS:
        shock = np.asarray(FIXED_SHOCKS[scenario_id], dtype=np.float64)
        latest = np.empty(VARIANT_COUNT, dtype=np.float64)
        worst = np.empty(VARIANT_COUNT, dtype=np.float64)
        for index, path in enumerate(paths):
            rows = [_numeric_array(row, "target_weights") for row in _path_value(path, "target_weights")]
            _require(len(rows) == len(origins) and all(row.size == len(sleeve_order) for row in rows), "target-weight dimensions differ")
            signed = np.asarray(
                [sum(weight * sleeve_shock for weight, sleeve_shock in zip(row, shock, strict=True)) for row in rows],
                dtype=np.float64,
            )
            latest[index] = signed[-1]
            worst[index] = float(np.min(signed))
            variant_rows[index]["fixed_signed_shocks"][scenario_id] = {
                "latest_target_signed_return": float(latest[index]),
                "worst_historical_target_signed_return": float(worst[index]),
            }
        stresses[scenario_id] = {
            "latest_target_signed_return": {
                "distribution": distribution_summary(latest),
                "reference_rates": _reference_rates(latest),
            },
            "worst_historical_target_signed_return": {
                "distribution": distribution_summary(worst),
                "reference_rates": _reference_rates(worst),
            },
        }
    windows: dict[str, Any] = {}
    for window_id, (start, end) in WINDOWS.items():
        positions = [index for index, origin in enumerate(origins) if start <= origin[:7] <= end]
        _require(bool(positions), f"historical window {window_id} is absent")
        compounded = np.prod(1.0 + returns[:, positions], axis=1) - 1.0
        _require(bool(np.isfinite(compounded).all()), "historical window outcome differs")
        for index, value in enumerate(compounded):
            variant_rows[index]["historical_windows"][window_id] = float(value)
        windows[window_id] = {
            "start": start,
            "end": end,
            "compounded_nominal_return": distribution_summary(compounded),
        }
    return {
        "variant_measurements": variant_rows,
        "observed_metric_distributions": observed,
        "fixed_signed_shocks": stresses,
        "historical_windows": windows,
    }


def _failure_detail(path: object) -> dict[str, Any]:
    detail = {
        "variant_id": _path_value(path, "variant_id"),
        "completed_origin_count": _path_value(path, "completed_origin_count"),
    }
    if isinstance(path, Mapping):
        names = sorted(name for name in path if str(name).startswith("failure"))
    else:
        names = sorted(name for name in getattr(path, "__dataclass_fields__", {}) if name.startswith("failure"))
    for name in names:
        detail[name] = _path_value(path, name)
    return detail


def build_risk_report(
    ledger: ledger_api.V6ModernLedger,
    *,
    ledger_sha256: str,
    replications: int = REPLICATIONS,
) -> dict[str, Any]:
    _require(type(replications) is int and replications > 0, "replication count differs")
    _require(isinstance(ledger_sha256, str) and _SHA256.fullmatch(ledger_sha256) is not None, "ledger SHA-256 differs")
    ledger_api.validate_ledger(ledger)
    point_ids = tuple(ledger_api.POINT_IDS)
    origins = tuple(ledger_api.ORIGINS)
    _require(point_ids == ("R04", "R06", "R08", "R10", "R12", "R14", "R16"), "point identity order differs")
    _require(len(origins) > 20, "origin count differs")
    sleeve_order = tuple(ledger.manifest.get("sleeve_order", ()))
    _require(sleeve_order == SLEEVE_ORDER, "sleeve identity or order differs")
    records = tuple(ledger.path_records)
    grouped = {point_id: [] for point_id in point_ids}
    for path in records:
        point_id = _path_value(path, "point_id")
        _require(point_id in grouped, "path point identity differs")
        grouped[point_id].append(path)
    _require(all(len(grouped[point_id]) == VARIANT_COUNT for point_id in point_ids), "point variant count differs")
    index_sets = {
        block: stationary_indices(len(origins), block, replications, ledger_sha256)
        for block in BLOCK_LENGTHS
    }
    point_results = []
    for point_id in point_ids:
        paths = grouped[point_id]
        incomplete = [path for path in paths if _path_value(path, "completed_origin_count") != len(origins)]
        if incomplete:
            point_results.append({
                "point_id": point_id,
                "status": "UNAVAILABLE_INCOMPLETE_PATHS",
                "complete_variant_count": VARIANT_COUNT - len(incomplete),
                "expected_variant_count": VARIANT_COUNT,
                "unavailability": [_failure_detail(path) for path in incomplete],
            })
            continue
        returns, turnovers, costs = _path_arrays(paths, origins)
        observed = _observed_point(paths, origins, sleeve_order)
        blocks = []
        for block in BLOCK_LENGTHS:
            intervals = bootstrap_sensitivity(returns, turnovers, costs, index_sets[block], batch_size=BATCH_SIZE)
            blocks.append({"block_length_months": block, "intervals": intervals})
        envelope = {
            metric: {
                reduction: {
                    "minimum_lower": min(row["intervals"][metric][reduction]["lower"] for row in blocks),
                    "maximum_upper": max(row["intervals"][metric][reduction]["upper"] for row in blocks),
                }
                for reduction in ("variant_median", "conservative_reduction")
            }
            for metric in METRICS
        }
        point_results.append({
            "point_id": point_id,
            "status": "AVAILABLE_COMPLETE_135_VARIANTS",
            "complete_variant_count": VARIANT_COUNT,
            "expected_variant_count": VARIANT_COUNT,
            **observed,
            "conditional_bootstrap": {
                "block_sensitivities": blocks,
                "labelled_block_length_envelope": envelope,
            },
        })
    return {
        "schema_version": "1.0",
        "status": "research_only_d1_v6_modern_risk",
        "ledger_sha256": ledger_sha256,
        "bindings": {
            "predecessor_d1a_preregistration_sha256": PREDECESSOR_D1A_PREREG_SHA256,
            "predecessor_d1b_preregistration_sha256": PREDECESSOR_D1B_PREREG_SHA256,
            "fixed_stress_contract_sha256": FIXED_STRESS_CONTRACT_SHA256,
        },
        "method": {
            "variant_count_per_point": VARIANT_COUNT,
            "observed_quantiles": [0.05, 0.25, 0.50, 0.75, 0.95],
            "bootstrap": "stationary_circular_common_indices",
            "block_lengths_months": list(BLOCK_LENGTHS),
            "replications_per_block_length": replications,
            "production_replications_per_block_length": REPLICATIONS,
            "batch_size": BATCH_SIZE,
            "bootstrap_quantiles": [0.05, 0.95],
            "rng": "PCG64",
            "numpy_version": np.__version__,
        },
        "point_results": point_results,
        "limitations": [
            "conditional_historical_sensitivity_not_confidence_interval_forecast_or_probability",
            "fixed_signed_shocks_are_not_forecasts_or_empirical_calibrations",
            "historical_windows_exclude_GFC_and_euro_area_stress",
            "variant_probabilities_unknown_and_variants_not_independent_observations",
            "no_real_return_tax_cash_hurdle_instrument_transition_or_live_cost_evidence",
            "no_risk_point_verdict_ranking_selection_allocation_or_automatic_portfolio_use",
        ],
        "portfolio_authority": "none",
        "allocation_deployment_orders_trades_authorized": False,
    }


__all__ = (
    "BATCH_SIZE",
    "BLOCK_LENGTHS",
    "D1V6ModernRiskError",
    "FIXED_SHOCKS",
    "METRICS",
    "REFERENCE_LINES",
    "REPLICATIONS",
    "SCENARIO_IDS",
    "WINDOWS",
    "bootstrap_seed",
    "bootstrap_sensitivity",
    "build_risk_report",
    "conservative_scores",
    "distribution_summary",
    "metric_values",
    "recovery_diagnostic",
    "stationary_indices",
)
