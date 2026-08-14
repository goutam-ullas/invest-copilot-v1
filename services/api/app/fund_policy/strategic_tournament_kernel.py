"""Results-blind, synthetic-only strategic tournament execution kernel."""

from __future__ import annotations

import importlib.metadata
import itertools
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np


ORDERED_SLEEVES = (
    "broad_commodities", "cash", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
)
FAMILY_IDS = (
    "fixed_policy", "inverse_volatility", "equal_risk_contribution",
    "minimum_variance", "maximum_diversification", "shrunk_mean_variance",
    "ellipsoidal_robust_mean_variance",
)
REQUIRED_NUMPY_VERSION = "2.1.3"
BOUNDS = np.asarray(((0.0, 0.15), (0.02, 0.40), (0.15, 0.65), (0.0, 0.20), (0.0, 0.25), (0.10, 0.50)))
INITIAL_HOLDINGS = np.asarray((0.05, 0.05, 0.50, 0.10, 0.10, 0.20))
FIXED_POLICIES = {
    "diversified_growth": np.asarray((0.10, 0.05, 0.40, 0.10, 0.15, 0.20)),
    "defensive_real_asset_balance": np.asarray((0.10, 0.15, 0.25, 0.15, 0.15, 0.20)),
}
STRESSES = {
    "equity_crash": (np.asarray((-0.15, 0.0, -0.35, 0.08, 0.0, 0.05)), 0.18),
    "inflation_shock": (np.asarray((0.25, 0.0, -0.15, 0.10, -0.08, -0.18)), 0.15),
    "rates_up": (np.asarray((0.05, 0.0, -0.10, -0.08, -0.10, -0.15)), 0.12),
    "liquidity_shock": (np.asarray((-0.20, 0.0, -0.25, -0.10, -0.08, -0.05)), 0.18),
}


class KernelError(ValueError):
    """Fail-closed synthetic kernel error."""


@dataclass(frozen=True)
class Configuration:
    configuration_id: str
    family_id: str
    parameters: Mapping[str, Any]
    complexity_rank: int


@dataclass(frozen=True)
class PathResult:
    family_id: str
    configuration_id: str
    interval: tuple[int, int]
    net_returns: tuple[float, ...]
    targets: tuple[tuple[float, ...], ...]
    valid: bool
    ledger: tuple[Mapping[str, Any], ...]
    failure_reason: str | None


@dataclass(frozen=True)
class TournamentResult:
    outer_paths: Mapping[str, tuple[PathResult, ...]]
    outer_selected_configurations: Mapping[str, tuple[str, ...]]
    final_selected_configurations: Mapping[str, str]
    final_selection_paths: Mapping[str, tuple[PathResult, ...]]
    holdout_paths: Mapping[str, PathResult]
    ledger: tuple[Mapping[str, Any], ...]


def assert_dependencies() -> None:
    actual = importlib.metadata.version("numpy")
    if actual != REQUIRED_NUMPY_VERSION or np.__version__ != REQUIRED_NUMPY_VERSION:
        raise KernelError(f"numpy dependency mismatch: required {REQUIRED_NUMPY_VERSION}, got {actual}/{np.__version__}")


def _product(grid: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    keys = tuple(grid)
    return [dict(zip(keys, values, strict=True)) for values in itertools.product(*(grid[key] for key in keys))]


def configuration_registry() -> tuple[Configuration, ...]:
    specs: list[tuple[str, list[dict[str, Any]]]] = [
        ("fixed_policy", [{"member_id": name} for name in FIXED_POLICIES]),
        ("inverse_volatility", _product({"lookback_months": (36, 60)})),
        ("equal_risk_contribution", _product({"lookback_months": (36, 60), "covariance_shrinkage": (0.5, 0.75)})),
        ("minimum_variance", _product({"lookback_months": (36, 60), "covariance_shrinkage": (0.5, 0.75)})),
        ("maximum_diversification", [{"lookback_months": 60, "covariance_shrinkage": 0.75}]),
        ("shrunk_mean_variance", _product({"lookback_months": (36, 60), "covariance_shrinkage": (0.5, 0.75), "mean_shrinkage": (0.75, 0.9), "risk_aversion": (6.0, 12.0)})),
        ("ellipsoidal_robust_mean_variance", _product({"lookback_months": (36, 60), "covariance_shrinkage": (0.5, 0.75), "mean_shrinkage": (0.75, 0.9), "risk_aversion": (6.0, 12.0), "uncertainty_radius": (1.645,)})),
    ]
    result: list[Configuration] = []
    rank = 0
    for family, members in specs:
        for params in members:
            suffix = "__".join(f"{key}={params[key]}" for key in params)
            result.append(Configuration(f"{family}__{suffix}", family, params, rank))
            rank += 1
    if len(result) != 45 or len({item.configuration_id for item in result}) != 45:
        raise KernelError("configuration registry is not exactly 45 unique entries")
    return tuple(result)


def _simplex_with_bounds(vector: np.ndarray) -> np.ndarray:
    lower, upper = BOUNDS[:, 0], BOUNDS[:, 1]
    lo = float(np.min(vector - upper)) - 1.0
    hi = float(np.max(vector - lower)) + 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        candidate = np.clip(vector - mid, lower, upper)
        if candidate.sum() > 1.0:
            lo = mid
        else:
            hi = mid
    return np.clip(vector - (lo + hi) / 2.0, lower, upper)


def _project_halfspace(vector: np.ndarray, normal: np.ndarray, limit: float) -> np.ndarray:
    excess = float(normal @ vector - limit)
    if excess <= 0.0:
        return vector
    return vector - excess * normal / float(normal @ normal)


def project_target(raw: Sequence[float], previous: Sequence[float]) -> np.ndarray:
    """Deterministic Dykstra-style projection onto frozen convex path constraints."""
    value = np.asarray(raw, dtype=np.float64)
    prior = np.asarray(previous, dtype=np.float64)
    if value.shape != (6,) or prior.shape != (6,) or not np.isfinite(value).all() or not np.isfinite(prior).all():
        raise KernelError("projection inputs must be finite six-vectors")
    value = _simplex_with_bounds(value)
    halfspaces = [
        (np.asarray((1, 0, 0, 1, 0, 0), dtype=float), 0.30),
        (np.asarray((0, -1, 0, 0, -1, -1), dtype=float), -0.25),
    ]
    for stress, limit in STRESSES.values():
        halfspaces.append((-stress, limit))
    for _ in range(100):
        old = value.copy()
        value = _simplex_with_bounds(value)
        for normal, limit in halfspaces:
            value = _project_halfspace(value, normal, limit)
        value = np.minimum(np.maximum(value, prior - 0.15), prior + 0.15)
        delta = value - prior
        one_way = 0.5 * float(np.abs(delta).sum())
        if one_way > 0.25:
            value = prior + delta * (0.25 / one_way)
        if float(value @ value) > 0.35:
            value *= math.sqrt(0.35 / float(value @ value))
        if float(np.max(np.abs(value - old))) <= 1e-12:
            break
    else:
        raise KernelError("projection did not converge")
    if not _basic_feasible(value, prior):
        raise KernelError("projected target is infeasible")
    return value


def _basic_feasible(weights: np.ndarray, previous: np.ndarray) -> bool:
    tol = 2e-9
    if abs(float(weights.sum()) - 1.0) > tol or np.any(weights < BOUNDS[:, 0] - tol) or np.any(weights > BOUNDS[:, 1] + tol):
        return False
    if weights[0] + weights[3] > 0.30 + tol or weights[1] + weights[4] + weights[5] < 0.25 - tol:
        return False
    if 0.5 * float(np.abs(weights - previous).sum()) > 0.25 + tol or float(np.max(np.abs(weights - previous))) > 0.15 + tol:
        return False
    if float(weights @ weights) > 0.35 + tol:
        return False
    return all(float(weights @ shock) >= -limit - tol for shock, limit in STRESSES.values())


def _moments(rows: np.ndarray, params: Mapping[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    lookback = int(params.get("lookback_months", len(rows)))
    if len(rows) < lookback:
        raise KernelError("insufficient estimation rows")
    sample = rows[-lookback:]
    mean = sample.mean(axis=0)
    covariance = np.cov(sample, rowvar=False, ddof=1)
    if covariance.shape != (6, 6) or not np.isfinite(covariance).all():
        raise KernelError("invalid covariance")
    alpha = float(params.get("covariance_shrinkage", 0.0))
    covariance = (1.0 - alpha) * covariance + alpha * np.diag(np.diag(covariance))
    covariance += np.eye(6) * 1e-10
    beta = float(params.get("mean_shrinkage", 0.0))
    mean = (1.0 - beta) * mean + beta * np.full(6, float(mean.mean()))
    return mean, covariance


def _projected_optimize(
    objective_gradient: Any, initial: np.ndarray, previous: np.ndarray, *, step_size: float,
) -> np.ndarray:
    weights = project_target(initial, previous)
    for iteration in range(100):
        gradient = np.asarray(objective_gradient(weights), dtype=float)
        if gradient.shape != (6,) or not np.isfinite(gradient).all():
            raise KernelError("optimizer emitted invalid gradient")
        candidate = project_target(weights - step_size / math.sqrt(iteration + 1.0) * gradient, previous)
        if float(np.max(np.abs(candidate - weights))) <= 1e-4:
            return candidate
        weights = candidate
    raise KernelError("deterministic optimizer did not converge")


def estimate_target(configuration: Configuration, estimation_rows: np.ndarray, previous: Sequence[float]) -> np.ndarray:
    assert_dependencies()
    rows = np.asarray(estimation_rows, dtype=np.float64)
    prior = np.asarray(previous, dtype=np.float64)
    if rows.ndim != 2 or rows.shape[1] != 6 or not np.isfinite(rows).all():
        raise KernelError("estimation matrix must be finite T-by-6")
    mean, covariance = _moments(rows, configuration.parameters)
    volatility = np.sqrt(np.maximum(np.diag(covariance), 1e-12))
    def admit(target: np.ndarray) -> np.ndarray:
        variance = float(target @ covariance @ target)
        if variance <= 0.0 or not math.isfinite(variance):
            raise KernelError("invalid ex-ante portfolio variance")
        shares = target * (covariance @ target) / variance
        if float(np.max(np.abs(shares))) > 0.50 + 2e-9:
            raise KernelError("ex-ante risk-contribution gate failed")
        return target
    if configuration.family_id == "fixed_policy":
        return admit(project_target(FIXED_POLICIES[str(configuration.parameters["member_id"])], prior))
    if configuration.family_id == "inverse_volatility":
        raw = 1.0 / volatility
        return admit(project_target(raw / raw.sum(), prior))
    inverse_covariance_one = np.linalg.solve(covariance, np.ones(6))
    minimum_variance_start = inverse_covariance_one / float(inverse_covariance_one.sum())
    spectral_radius = max(float(np.linalg.eigvalsh(covariance).max()), 1e-10)
    if configuration.family_id == "minimum_variance":
        return admit(_projected_optimize(
            lambda w: 2.0 * covariance @ w, minimum_variance_start, prior,
            step_size=0.95 / (2.0 * spectral_radius),
        ))
    if configuration.family_id == "shrunk_mean_variance":
        risk = float(configuration.parameters["risk_aversion"])
        start = np.linalg.solve(risk * covariance, mean)
        return admit(_projected_optimize(
            lambda w: risk * covariance @ w - mean, start, prior,
            step_size=0.95 / (risk * spectral_radius),
        ))
    if configuration.family_id == "ellipsoidal_robust_mean_variance":
        risk = float(configuration.parameters["risk_aversion"])
        radius = float(configuration.parameters["uncertainty_radius"])
        uncertainty = np.diag(np.maximum(np.diag(covariance) / len(rows), 1e-12))
        def robust_gradient(w: np.ndarray) -> np.ndarray:
            scale = math.sqrt(max(float(w @ uncertainty @ w), 1e-18))
            return risk * covariance @ w - mean + radius * (uncertainty @ w) / scale
        start = np.linalg.solve(risk * covariance + radius * uncertainty, mean)
        return admit(_projected_optimize(
            robust_gradient, start, prior, step_size=0.10 / (risk * spectral_radius),
        ))
    if configuration.family_id == "maximum_diversification":
        def negative_ratio_gradient(w: np.ndarray) -> np.ndarray:
            variance = max(float(w @ covariance @ w), 1e-18)
            numerator = float(volatility @ w)
            return -(volatility / math.sqrt(variance) - numerator * (covariance @ w) / variance ** 1.5)
        raw = np.linalg.solve(covariance, volatility)
        raw = np.maximum(raw, 1e-12)
        return admit(_projected_optimize(negative_ratio_gradient, raw / raw.sum(), prior, step_size=1e-5))
    if configuration.family_id == "equal_risk_contribution":
        risk_budget = np.full(6, 1.0 / 6.0)
        x = (1.0 / volatility).astype(float)
        x /= float(x.sum())
        for _ in range(200):
            old = x.copy()
            for index in range(6):
                diagonal = float(covariance[index, index])
                cross = float(covariance[index] @ x - diagonal * x[index])
                discriminant = cross * cross + 4.0 * diagonal * risk_budget[index]
                x[index] = (-cross + math.sqrt(discriminant)) / (2.0 * diagonal)
            if float(np.max(np.abs(x - old))) <= 1e-8:
                break
        else:
            raise KernelError("ERC coordinate solver did not converge")
        target = project_target(x / float(x.sum()), prior)
        return admit(target)
    raise KernelError(f"unknown family: {configuration.family_id}")


def certainty_equivalent(net_returns: Sequence[float]) -> float:
    values = np.asarray(net_returns, dtype=float)
    if values.ndim != 1 or len(values) < 2 or not np.isfinite(values).all():
        raise KernelError("CE requires at least two finite returns")
    return float(values.mean() - 3.0 * values.var(ddof=1))


def execute_path(
    returns: np.ndarray, configuration: Configuration, interval: Sequence[int],
    *, estimation_stop: int, date_labels: Sequence[str] | None = None,
) -> PathResult:
    matrix = np.asarray(returns, dtype=np.float64)
    start, stop = map(int, interval)
    if matrix.ndim != 2 or matrix.shape[1] != 6 or not np.isfinite(matrix).all() or start < 0 or stop > len(matrix) or start >= stop:
        raise KernelError("invalid synthetic return matrix or interval")
    holdings = INITIAL_HOLDINGS.copy()
    net: list[float] = []
    targets: list[tuple[float, ...]] = []
    ledger: list[Mapping[str, Any]] = []
    failed: str | None = None
    for month in range(start, stop):
        rebalance = (month - start) % 3 == 0
        if rebalance and failed is None:
            available_stop = min(month, estimation_stop if month == start else month)
            try:
                target = estimate_target(configuration, matrix[:available_stop], holdings)
                turnover = 0.5 * float(np.abs(target - holdings).sum())
                cost = turnover * 0.003
                holdings = target
                targets.append(tuple(map(float, target)))
            except KernelError as exc:
                failed = str(exc)
                turnover, cost = 0.0, 0.0
        else:
            turnover, cost = 0.0, 0.0
        gross_asset_return = float(holdings @ matrix[month])
        monthly_net = (1.0 - cost) * (1.0 + gross_asset_return) - 1.0
        denominator = 1.0 + gross_asset_return
        if denominator <= 0.0 or not math.isfinite(monthly_net):
            failed = failed or "invalid wealth evolution"
            monthly_net = float("nan")
        else:
            holdings = holdings * (1.0 + matrix[month]) / denominator
        ledger.append({
            "month_index": month,
            "timestamp": None if date_labels is None else date_labels[month],
            "rebalance": rebalance,
            "information_return_interval": [0, min(month, estimation_stop if month == start else month)],
            "one_way_turnover": turnover,
            "cost": cost,
            "valid": failed is None,
        })
        net.append(monthly_net)
    return PathResult(configuration.family_id, configuration.configuration_id, (start, stop), tuple(net), tuple(targets), failed is None, tuple(ledger), failed)


def _choose_configuration(paths_by_configuration: Mapping[str, Sequence[PathResult]], registry: Mapping[str, Configuration]) -> str:
    scored: list[tuple[float, int, str]] = []
    for config_id, paths in paths_by_configuration.items():
        if len(paths) == 0 or any(not path.valid for path in paths):
            continue
        score = float(np.median([certainty_equivalent(path.net_returns) for path in paths]))
        scored.append((-score, registry[config_id].complexity_rank, config_id))
    if not scored:
        raise KernelError("family has no valid configuration")
    return min(scored)[2]


def execute_tournament_synthetic(
    returns: np.ndarray, outer_schedule: Mapping[str, Any], final_schedule: Mapping[str, Any],
    *, date_labels: Sequence[str] | None = None,
) -> TournamentResult:
    """Replay the complete seven-family procedure on caller-supplied synthetic rows."""
    assert_dependencies()
    matrix = np.asarray(returns, dtype=np.float64)
    if matrix.shape != (182, 6) or not np.isfinite(matrix).all():
        raise KernelError("synthetic tournament requires exactly 182 finite monthly six-sleeve rows")
    configs = configuration_registry()
    registry = {item.configuration_id: item for item in configs}
    by_family = {family: tuple(item for item in configs if item.family_id == family) for family in FAMILY_IDS}
    outer_paths: dict[str, list[PathResult]] = {family: [] for family in FAMILY_IDS}
    outer_selected: dict[str, list[str]] = {family: [] for family in FAMILY_IDS}
    master_ledger: list[Mapping[str, Any]] = []
    for outer in outer_schedule["folds"]:
        for family in FAMILY_IDS:
            candidates: dict[str, list[PathResult]] = {}
            for config in by_family[family]:
                candidates[config.configuration_id] = [
                    execute_path(matrix, config, inner["validation_return_interval"], estimation_stop=inner["estimation_return_interval"][1], date_labels=date_labels)
                    for inner in outer["inner_schedule_recomputed_for_this_outer_fold"]
                ]
            try:
                chosen = _choose_configuration(candidates, registry)
            except KernelError as exc:
                outer_selected[family].append("__NO_VALID_CONFIGURATION__")
                master_ledger.append({"phase": "outer", "fold": outer["fold"], "family_id": family, "selected_configuration_id": None, "valid": False, "failure_reason": str(exc)})
                continue
            path = execute_path(matrix, registry[chosen], outer["outer_validation_return_interval"], estimation_stop=outer["outer_training_return_interval"][1], date_labels=date_labels)
            outer_selected[family].append(chosen)
            outer_paths[family].append(path)
            master_ledger.append({"phase": "outer", "fold": outer["fold"], "family_id": family, "selected_configuration_id": chosen, "valid": path.valid})
    final_paths: dict[str, list[PathResult]] = {family: [] for family in FAMILY_IDS}
    final_selected: dict[str, str] = {}
    holdout_paths: dict[str, PathResult] = {}
    for family in FAMILY_IDS:
        candidate_paths: dict[str, list[PathResult]] = {}
        for config in by_family[family]:
            candidate_paths[config.configuration_id] = [
                execute_path(matrix, config, fold["outer_validation_return_interval"], estimation_stop=fold["outer_training_return_interval"][1], date_labels=date_labels)
                for fold in final_schedule["folds"]
            ]
        try:
            chosen = _choose_configuration(candidate_paths, registry)
        except KernelError as exc:
            final_selected[family] = "__NO_VALID_CONFIGURATION__"
            master_ledger.append({"phase": "final_selection", "family_id": family, "selected_configuration_id": None, "valid": False, "failure_reason": str(exc)})
            continue
        final_selected[family] = chosen
        final_paths[family] = candidate_paths[chosen]
        holdout_paths[family] = execute_path(matrix, registry[chosen], outer_schedule["holdout_return_cell_interval"], estimation_stop=outer_schedule["champion_freeze_boundary"], date_labels=date_labels)
        master_ledger.append({"phase": "final_and_synthetic_holdout", "family_id": family, "selected_configuration_id": chosen, "valid": holdout_paths[family].valid})
    return TournamentResult(
        {key: tuple(value) for key, value in outer_paths.items()},
        {key: tuple(value) for key, value in outer_selected.items()}, final_selected,
        {key: tuple(value) for key, value in final_paths.items()}, holdout_paths,
        tuple(master_ledger),
    )


__all__ = [
    "Configuration", "FAMILY_IDS", "FIXED_POLICIES", "INITIAL_HOLDINGS", "KernelError",
    "ORDERED_SLEEVES", "PathResult", "REQUIRED_NUMPY_VERSION", "TournamentResult",
    "assert_dependencies", "certainty_equivalent", "configuration_registry", "estimate_target",
    "execute_path", "execute_tournament_synthetic", "project_target",
]
