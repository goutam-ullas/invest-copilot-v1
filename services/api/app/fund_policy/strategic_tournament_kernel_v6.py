"""Results-blind strategic tournament v6 synthetic execution kernel.

The module accepts only caller-owned finite synthetic matrices.  It has no data
provider, portfolio, allocation, order, or trading surface.
"""

from __future__ import annotations

import calendar
import hashlib
import importlib.metadata
import itertools
import json
import math
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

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
NO_VALID_CONFIGURATION = "__NO_VALID_CONFIGURATION__"
BOUNDS = np.asarray(((0.0, 0.15), (0.02, 0.40), (0.15, 0.65), (0.0, 0.20), (0.0, 0.25), (0.10, 0.50)), dtype=np.float64)
INITIAL_HOLDINGS = np.asarray((0.05, 0.05, 0.50, 0.10, 0.10, 0.20), dtype=np.float64)
FIXED_POLICIES = MappingProxyType({
    "diversified_growth": np.asarray((0.10, 0.05, 0.40, 0.10, 0.15, 0.20), dtype=np.float64),
    "defensive_real_asset_balance": np.asarray((0.10, 0.15, 0.25, 0.15, 0.15, 0.20), dtype=np.float64),
})
STRESSES = MappingProxyType({
    "equity_crash": (np.asarray((-0.15, 0.0, -0.35, 0.08, 0.0, 0.05)), 0.18),
    "inflation_shock": (np.asarray((0.25, 0.0, -0.15, 0.10, -0.08, -0.18)), 0.15),
    "rates_up": (np.asarray((0.05, 0.0, -0.10, -0.08, -0.10, -0.15)), 0.12),
    "liquidity_shock": (np.asarray((-0.20, 0.0, -0.25, -0.10, -0.08, -0.05)), 0.18),
})
OUTER_PARAMETERS = MappingProxyType({
    "effective_lookback": 60, "inner_folds": 2, "inner_validation": 6,
    "outer_folds": 5, "outer_validation": 12, "outer_step": 12,
    "holdout_return_months": 36, "inner_label_overlap_purge": 1,
    "inner_publication_gap": 1, "inner_post_validation_embargo": 1,
    "outer_label_overlap_purge": 1, "outer_publication_gap": 1,
    "outer_post_validation_embargo": 1, "pre_holdout_seal": 0,
})
FINAL_FIXED_PARAMETERS = MappingProxyType({
    "inner_folds": 2, "inner_validation": 6, "outer_folds": 2,
    "outer_validation": 6, "outer_step": 6, "holdout_return_months": 36,
    "inner_label_overlap_purge": 1, "inner_publication_gap": 1,
    "inner_post_validation_embargo": 1, "outer_label_overlap_purge": 1,
    "outer_publication_gap": 1, "outer_post_validation_embargo": 1,
    "pre_holdout_seal": 0,
})
FAMILY_COMPLEXITY_RANK = MappingProxyType({family: rank for rank, family in enumerate(FAMILY_IDS)})
PROJECTION_TOLERANCE = 1e-11
PROJECTION_MAX_ITERATIONS = 20_000
ONE_WAY_COST_RATE = 0.003


class KernelV6Error(ValueError):
    """Fail-closed v6 kernel error."""


@dataclass(frozen=True)
class EligibleCalendarContract:
    schema_version: str
    source_kind: str
    source_artifact_sha256: str
    date_labels: tuple[str, ...]
    n_returns: int
    labels_sha256: str
    contract_sha256: str


@dataclass(frozen=True)
class Configuration:
    configuration_id: str
    family_id: str
    parameters: Mapping[str, Any]
    complexity_rank: int


@dataclass(frozen=True)
class PathResult:
    path_id: str
    phase: str
    fold: str
    family_id: str
    configuration_id: str
    interval: tuple[int, int]
    net_returns: tuple[float, ...]
    valid: bool
    failure_reason: str | None
    ledger: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class FamilyResult:
    family_id: str
    valid: bool
    score: float | None
    outer_selected_configurations: tuple[str, ...]
    outer_path_ids: tuple[str, ...]
    failure_reason: str | None


@dataclass(frozen=True)
class TournamentResult:
    valid: bool
    n_returns: int
    schedule_sha256: str
    family_results: Mapping[str, FamilyResult]
    frozen_family_id: str | None
    final_configuration_id: str | None
    holdout_path_id: str | None
    paths: Mapping[str, PathResult]
    ledger: tuple[Mapping[str, Any], ...]
    failure_reason: str | None


@dataclass(frozen=True)
class BatchResult:
    results: tuple[TournamentResult | None, ...]
    failures: tuple[str | None, ...]


def assert_dependencies() -> None:
    actual = importlib.metadata.version("numpy")
    if actual != REQUIRED_NUMPY_VERSION or np.__version__ != REQUIRED_NUMPY_VERSION:
        raise KernelV6Error(f"numpy dependency mismatch: required {REQUIRED_NUMPY_VERSION}, got {actual}/{np.__version__}")


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _calendar_payload(
    source_kind: str, source_artifact_sha256: str, date_labels: Sequence[str], labels_sha256: str,
) -> dict[str, Any]:
    return {
        "schema_version": "strategic-eligible-calendar:v1",
        "source_kind": source_kind,
        "source_artifact_sha256": source_artifact_sha256,
        "date_labels": list(date_labels),
        "n_returns": len(date_labels),
        "labels_sha256": labels_sha256,
    }


def _validate_date_labels(labels: Sequence[str]) -> tuple[str, ...]:
    if isinstance(labels, (str, bytes)) or not isinstance(labels, Sequence) or not labels:
        raise KernelV6Error("date labels must be a nonempty sequence")
    parsed: list[date] = []
    normalized: list[str] = []
    for label in labels:
        if not isinstance(label, str):
            raise KernelV6Error("date labels must be ISO strings")
        try:
            current = date.fromisoformat(label)
        except ValueError as exc:
            raise KernelV6Error("date labels must be valid ISO dates") from exc
        if current.isoformat() != label or current.day != calendar.monthrange(current.year, current.month)[1]:
            raise KernelV6Error("date labels must be canonical calendar month ends")
        parsed.append(current)
        normalized.append(label)
    for previous, current in zip(parsed, parsed[1:], strict=False):
        expected_year = previous.year + (1 if previous.month == 12 else 0)
        expected_month = 1 if previous.month == 12 else previous.month + 1
        if (current.year, current.month) != (expected_year, expected_month):
            raise KernelV6Error("date labels must be unique, ordered, and monthly contiguous")
    return tuple(normalized)


def authenticate_eligible_calendar(
    date_labels: Sequence[str], *, source_kind: str, source_artifact_sha256: str,
) -> EligibleCalendarContract:
    labels = _validate_date_labels(date_labels)
    if source_kind not in {"governed_exact_date_eligibility", "synthetic_test_fixture"}:
        raise KernelV6Error("calendar source kind is not authorized")
    if len(source_artifact_sha256) != 64 or any(character not in "0123456789abcdef" for character in source_artifact_sha256):
        raise KernelV6Error("calendar source artifact digest is invalid")
    labels_sha = _canonical_sha(list(labels))
    payload = _calendar_payload(source_kind, source_artifact_sha256, labels, labels_sha)
    return EligibleCalendarContract(
        payload["schema_version"], source_kind, source_artifact_sha256, labels,
        len(labels), labels_sha, _canonical_sha(payload),
    )


def validate_eligible_calendar(contract: EligibleCalendarContract) -> EligibleCalendarContract:
    if type(contract) is not EligibleCalendarContract:
        raise KernelV6Error("eligible calendar must be an authenticated v6 contract")
    rebuilt = authenticate_eligible_calendar(
        contract.date_labels, source_kind=contract.source_kind,
        source_artifact_sha256=contract.source_artifact_sha256,
    )
    if rebuilt != contract:
        raise KernelV6Error("eligible calendar authentication failed")
    return contract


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
        for parameters in members:
            suffix = "__".join(f"{key}={parameters[key]}" for key in parameters)
            result.append(Configuration(f"{family}__{suffix}", family, MappingProxyType(parameters), rank))
            rank += 1
    if len(result) != 45 or len({item.configuration_id for item in result}) != 45:
        raise KernelV6Error("configuration registry is not exactly 45 unique entries")
    return tuple(result)


def project_bounded_simplex(raw: Sequence[float], lower: Sequence[float], upper: Sequence[float]) -> np.ndarray:
    """Exact KKT-form Euclidean projection using deterministic breakpoint bisection."""
    vector = np.asarray(raw, dtype=np.float64)
    lo_bounds = np.asarray(lower, dtype=np.float64)
    hi_bounds = np.asarray(upper, dtype=np.float64)
    if vector.ndim != 1 or vector.shape != lo_bounds.shape or vector.shape != hi_bounds.shape:
        raise KernelV6Error("bounded-simplex vectors must have identical one-dimensional shapes")
    if not np.isfinite(vector).all() or not np.isfinite(lo_bounds).all() or not np.isfinite(hi_bounds).all():
        raise KernelV6Error("bounded-simplex vectors must be finite")
    if np.any(lo_bounds > hi_bounds) or float(lo_bounds.sum()) > 1.0 or float(hi_bounds.sum()) < 1.0:
        raise KernelV6Error("bounded simplex is infeasible")
    low = float(np.min(vector - hi_bounds))
    high = float(np.max(vector - lo_bounds))
    for _ in range(160):
        threshold = (low + high) / 2.0
        candidate = np.clip(vector - threshold, lo_bounds, hi_bounds)
        if float(candidate.sum()) > 1.0:
            low = threshold
        else:
            high = threshold
    result = np.clip(vector - (low + high) / 2.0, lo_bounds, hi_bounds)
    residual = 1.0 - float(result.sum())
    free = np.flatnonzero((result > lo_bounds + 1e-13) & (result < hi_bounds - 1e-13))
    if free.size:
        result[free] += residual / free.size
    elif abs(residual) > 2e-12:
        raise KernelV6Error("bounded-simplex projection residual cannot be repaired")
    if abs(float(result.sum()) - 1.0) > 2e-12:
        raise KernelV6Error("bounded-simplex projection failed")
    return result


def _project_halfspace(value: np.ndarray, normal: np.ndarray, limit: float) -> np.ndarray:
    excess = float(normal @ value - limit)
    return value if excess <= 0.0 else value - excess * normal / float(normal @ normal)


def _project_l1_ball(value: np.ndarray, center: np.ndarray, radius: float) -> np.ndarray:
    delta = value - center
    if float(np.abs(delta).sum()) <= radius:
        return value
    absolute = np.abs(delta)
    ordered = np.sort(absolute)[::-1]
    cumulative = np.cumsum(ordered)
    indices = np.arange(1, len(ordered) + 1)
    active = np.nonzero(ordered - (cumulative - radius) / indices > 0.0)[0]
    threshold = float((cumulative[active[-1]] - radius) / (active[-1] + 1))
    return center + np.sign(delta) * np.maximum(absolute - threshold, 0.0)


def _project_l2_ball(value: np.ndarray, radius: float) -> np.ndarray:
    norm = float(np.linalg.norm(value))
    return value if norm <= radius else value * (radius / norm)


def _projection_operators(previous: np.ndarray) -> tuple[Any, ...]:
    lower = np.maximum(BOUNDS[:, 0], previous - 0.15)
    upper = np.minimum(BOUNDS[:, 1], previous + 0.15)
    operators: list[Any] = [lambda value: project_bounded_simplex(value, lower, upper)]
    operators.extend((
        lambda value: _project_halfspace(value, np.asarray((1, 0, 0, 1, 0, 0), dtype=float), 0.30),
        lambda value: _project_halfspace(value, np.asarray((0, -1, 0, 0, -1, -1), dtype=float), -0.25),
    ))
    for shock, limit in STRESSES.values():
        normal = -shock.copy()
        operators.append(lambda value, normal=normal, limit=limit: _project_halfspace(value, normal, limit))
    operators.extend((
        lambda value: _project_l1_ball(value, previous, 0.50),
        lambda value: _project_l2_ball(value, math.sqrt(0.35)),
    ))
    return tuple(operators)


def _basic_feasible(weights: np.ndarray, previous: np.ndarray, tolerance: float = 2e-9) -> bool:
    if abs(float(weights.sum()) - 1.0) > tolerance:
        return False
    if np.any(weights < BOUNDS[:, 0] - tolerance) or np.any(weights > BOUNDS[:, 1] + tolerance):
        return False
    if weights[0] + weights[3] > 0.30 + tolerance or weights[1] + weights[4] + weights[5] < 0.25 - tolerance:
        return False
    if np.max(np.abs(weights - previous)) > 0.15 + tolerance:
        return False
    if 0.5 * float(np.abs(weights - previous).sum()) > 0.25 + tolerance:
        return False
    if float(weights @ weights) > 0.35 + tolerance:
        return False
    return all(float(weights @ shock) >= -limit - tolerance for shock, limit in STRESSES.values())


def project_target(raw: Sequence[float], previous: Sequence[float]) -> np.ndarray:
    """Euclidean projection onto the intersection via convergent Dykstra updates."""
    value = np.asarray(raw, dtype=np.float64)
    prior = np.asarray(previous, dtype=np.float64)
    if value.shape != (6,) or prior.shape != (6,) or not np.isfinite(value).all() or not np.isfinite(prior).all():
        raise KernelV6Error("projection inputs must be finite six-vectors")
    operators = _projection_operators(prior)
    corrections = [np.zeros(6, dtype=np.float64) for _ in operators]
    current = value.copy()
    for _ in range(PROJECTION_MAX_ITERATIONS):
        prior_cycle = current.copy()
        for index, operator in enumerate(operators):
            corrected = current + corrections[index]
            projected = operator(corrected)
            corrections[index] = corrected - projected
            current = projected
        if float(np.max(np.abs(current - prior_cycle))) <= PROJECTION_TOLERANCE and _basic_feasible(current, prior):
            return current
    raise KernelV6Error("Euclidean projection did not converge")


def _moments(rows: np.ndarray, parameters: Mapping[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    lookback = int(parameters.get("lookback_months", len(rows)))
    if len(rows) < lookback:
        raise KernelV6Error("insufficient estimation rows")
    sample = rows[-lookback:]
    mean = sample.mean(axis=0)
    covariance = np.cov(sample, rowvar=False, ddof=1)
    if covariance.shape != (6, 6) or not np.isfinite(covariance).all():
        raise KernelV6Error("invalid covariance")
    alpha = float(parameters.get("covariance_shrinkage", 0.0))
    covariance = (1.0 - alpha) * covariance + alpha * np.diag(np.diag(covariance)) + np.eye(6) * 1e-10
    beta = float(parameters.get("mean_shrinkage", 0.0))
    mean = (1.0 - beta) * mean + beta * np.full(6, float(mean.mean()))
    return mean, covariance


def _projected_optimize(objective_gradient: Any, initial: np.ndarray, previous: np.ndarray, *, step_size: float) -> np.ndarray:
    weights = project_target(initial, previous)
    for iteration in range(100):
        gradient = np.asarray(objective_gradient(weights), dtype=np.float64)
        if gradient.shape != (6,) or not np.isfinite(gradient).all():
            raise KernelV6Error("optimizer emitted invalid gradient")
        candidate = project_target(weights - step_size / math.sqrt(iteration + 1.0) * gradient, previous)
        if float(np.max(np.abs(candidate - weights))) <= 1e-4:
            return candidate
        weights = candidate
    raise KernelV6Error("deterministic optimizer did not converge")


def estimate_target(configuration: Configuration, estimation_rows: np.ndarray, previous: Sequence[float]) -> np.ndarray:
    assert_dependencies()
    rows = np.asarray(estimation_rows, dtype=np.float64)
    prior = np.asarray(previous, dtype=np.float64)
    if rows.ndim != 2 or rows.shape[1:] != (6,) or not np.isfinite(rows).all():
        raise KernelV6Error("estimation matrix must be finite T-by-6")
    mean, covariance = _moments(rows, configuration.parameters)
    volatility = np.sqrt(np.maximum(np.diag(covariance), 1e-12))

    def admit(target: np.ndarray) -> np.ndarray:
        variance = float(target @ covariance @ target)
        if variance <= 0.0 or not math.isfinite(variance):
            raise KernelV6Error("invalid ex-ante portfolio variance")
        shares = target * (covariance @ target) / variance
        if float(np.max(np.abs(shares))) > 0.50 + 2e-9:
            raise KernelV6Error("ex-ante risk-contribution gate failed")
        return target

    family = configuration.family_id
    if family == "fixed_policy":
        return admit(project_target(FIXED_POLICIES[str(configuration.parameters["member_id"])], prior))
    if family == "inverse_volatility":
        raw = 1.0 / volatility
        return admit(project_target(raw / raw.sum(), prior))
    inverse_covariance_one = np.linalg.solve(covariance, np.ones(6))
    minimum_variance_start = inverse_covariance_one / float(inverse_covariance_one.sum())
    spectral_radius = max(float(np.linalg.eigvalsh(covariance).max()), 1e-10)
    if family == "minimum_variance":
        return admit(_projected_optimize(lambda w: 2.0 * covariance @ w, minimum_variance_start, prior, step_size=0.95 / (2.0 * spectral_radius)))
    if family == "shrunk_mean_variance":
        risk = float(configuration.parameters["risk_aversion"])
        start = np.linalg.solve(risk * covariance, mean)
        return admit(_projected_optimize(lambda w: risk * covariance @ w - mean, start, prior, step_size=0.95 / (risk * spectral_radius)))
    if family == "ellipsoidal_robust_mean_variance":
        risk = float(configuration.parameters["risk_aversion"])
        radius = float(configuration.parameters["uncertainty_radius"])
        uncertainty = np.diag(np.maximum(np.diag(covariance) / len(rows), 1e-12))
        def gradient(w: np.ndarray) -> np.ndarray:
            scale = math.sqrt(max(float(w @ uncertainty @ w), 1e-18))
            return risk * covariance @ w - mean + radius * (uncertainty @ w) / scale
        start = np.linalg.solve(risk * covariance + radius * uncertainty, mean)
        return admit(_projected_optimize(gradient, start, prior, step_size=0.10 / (risk * spectral_radius)))
    if family == "maximum_diversification":
        def gradient(w: np.ndarray) -> np.ndarray:
            variance = max(float(w @ covariance @ w), 1e-18)
            numerator = float(volatility @ w)
            return -(volatility / math.sqrt(variance) - numerator * (covariance @ w) / variance ** 1.5)
        raw = np.linalg.solve(covariance, volatility)
        raw = np.maximum(raw, 1e-12)
        return admit(_projected_optimize(gradient, raw / raw.sum(), prior, step_size=1e-5))
    if family == "equal_risk_contribution":
        budget = np.full(6, 1.0 / 6.0)
        x = 1.0 / volatility
        x /= float(x.sum())
        for _ in range(200):
            old = x.copy()
            for index in range(6):
                diagonal = float(covariance[index, index])
                cross = float(covariance[index] @ x - diagonal * x[index])
                discriminant = cross * cross + 4.0 * diagonal * budget[index]
                x[index] = (-cross + math.sqrt(discriminant)) / (2.0 * diagonal)
            if float(np.max(np.abs(x - old))) <= 1e-8:
                break
        else:
            raise KernelV6Error("ERC coordinate solver did not converge")
        return admit(project_target(x / float(x.sum()), prior))
    raise KernelV6Error(f"unknown family: {family}")


def certainty_equivalent(net_returns: Sequence[float]) -> float:
    values = np.asarray(net_returns, dtype=np.float64)
    if values.ndim != 1 or len(values) < 2 or not np.isfinite(values).all():
        raise KernelV6Error("CE requires at least two finite returns")
    return float(values.mean() - 3.0 * values.var(ddof=1))


def _event(**values: Any) -> Mapping[str, Any]:
    base = {
        "event_type": None, "phase": None, "fold": None, "family_id": None,
        "configuration_id": None, "path_id": None, "month_index": None,
        "timestamp": None, "information_return_interval": None, "rebalance": None,
        "pretrade_holdings": None, "target_holdings": None,
        "post_return_holdings": None, "turnover": None, "cost": None,
        "net_return": None, "selected": None, "score": None, "valid": None,
        "failure_reason": None,
    }
    base.update(values)
    return MappingProxyType(base)


def execute_path(
    returns: np.ndarray, configuration: Configuration, interval: Sequence[int], *,
    estimation_stop: int, phase: str, fold: str, date_labels: Sequence[str],
) -> PathResult:
    matrix = np.asarray(returns, dtype=np.float64)
    if isinstance(interval, (str, bytes)) or len(interval) != 2:
        raise KernelV6Error("path interval must contain exactly two integers")
    start, stop = interval
    if type(start) is not int or type(stop) is not int:
        raise KernelV6Error("path interval boundaries must be integers")
    if matrix.ndim != 2 or matrix.shape[1:] != (6,) or not np.isfinite(matrix).all():
        raise KernelV6Error("return matrix must be finite T-by-6")
    labels = _validate_date_labels(date_labels)
    if len(labels) != len(matrix) or start < 0 or stop > len(matrix) or start >= stop or not 0 <= estimation_stop <= start:
        raise KernelV6Error("path matrix, labels, interval, or estimation boundary is invalid")
    path_id = f"{phase}|{fold}|{configuration.family_id}|{configuration.configuration_id}|{start}:{stop}"
    holdings = INITIAL_HOLDINGS.copy()
    net: list[float] = []
    ledger: list[Mapping[str, Any]] = []
    failure: str | None = None
    for month in range(start, stop):
        pretrade = holdings.copy()
        rebalance = (month - start) % 3 == 0
        turnover = 0.0
        cost = 0.0
        information_stop = min(month, estimation_stop if month == start else month)
        if rebalance and failure is None:
            try:
                holdings = estimate_target(configuration, matrix[:information_stop], holdings)
                turnover = 0.5 * float(np.abs(holdings - pretrade).sum())
                cost = turnover * ONE_WAY_COST_RATE
            except (KernelV6Error, np.linalg.LinAlgError, FloatingPointError) as exc:
                failure = str(exc)
                holdings = pretrade
        target = holdings.copy()
        gross = float(target @ matrix[month])
        monthly_net = (1.0 - cost) * (1.0 + gross) - 1.0
        denominator = 1.0 + gross
        post = target.copy()
        if denominator <= 0.0 or not math.isfinite(monthly_net):
            failure = failure or "invalid wealth evolution"
            monthly_net = float("nan")
        else:
            post = target * (1.0 + matrix[month]) / denominator
            holdings = post
        net.append(monthly_net)
        ledger.append(_event(
            event_type="month", phase=phase, fold=fold,
            family_id=configuration.family_id, configuration_id=configuration.configuration_id,
            path_id=path_id, month_index=month, timestamp=labels[month],
            information_return_interval=[0, information_stop], rebalance=rebalance,
            pretrade_holdings=tuple(map(float, pretrade)), target_holdings=tuple(map(float, target)),
            post_return_holdings=tuple(map(float, post)), turnover=turnover, cost=cost,
            net_return=monthly_net, selected=False, valid=failure is None,
            failure_reason=failure,
        ))
    return PathResult(path_id, phase, fold, configuration.family_id, configuration.configuration_id,
                      (start, stop), tuple(net), failure is None, failure, tuple(ledger))


def _choose_configuration(
    candidates: Mapping[str, Sequence[PathResult]], registry: Mapping[str, Configuration],
) -> tuple[str | None, float | None, str | None]:
    scored: list[tuple[float, int, str]] = []
    for configuration_id, paths in candidates.items():
        if not paths or any(not path.valid for path in paths):
            continue
        score = float(np.median([certainty_equivalent(path.net_returns) for path in paths]))
        scored.append((-score, registry[configuration_id].complexity_rank, configuration_id))
    if not scored:
        return None, None, "no-valid-config"
    score, _, configuration_id = min(scored)
    return configuration_id, -score, None


def generated_authenticated_schedules(
    contract: EligibleCalendarContract, asserted_schedules: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    from app.fund_policy.calendar_fold_contract_v4 import strategic_fold_count, strategic_schedule

    authenticated = validate_eligible_calendar(contract)
    n_returns = authenticated.n_returns
    available = strategic_fold_count(n_returns=n_returns, **{key: OUTER_PARAMETERS[key] for key in (
        "effective_lookback", "inner_folds", "inner_validation", "outer_validation",
        "outer_step", "holdout_return_months", "inner_label_overlap_purge",
        "inner_publication_gap", "outer_label_overlap_purge", "outer_publication_gap",
        "pre_holdout_seal",
    )})
    if available < 5:
        raise KernelV6Error(f"authenticated eligible calendar supports {available} of 5 required outer folds")
    outer = strategic_schedule(n_returns=n_returns, **dict(OUTER_PARAMETERS))
    final = strategic_schedule(n_returns=n_returns, effective_lookback=n_returns - 64, **dict(FINAL_FIXED_PARAMETERS))
    schedules = {"outer": outer, "final": final}
    schedule_sha = _canonical_sha(schedules)
    if asserted_schedules is not None:
        if not isinstance(asserted_schedules, Mapping) or set(asserted_schedules) != {"outer", "final", "sha256"}:
            raise KernelV6Error("asserted schedules have invalid schema")
        if asserted_schedules["outer"] != outer or asserted_schedules["final"] != final or asserted_schedules["sha256"] != schedule_sha:
            raise KernelV6Error("caller-supplied schedule assertion differs from authenticated fold-v4 generation")
    return outer, final, schedule_sha


def _record_path(paths: dict[str, PathResult], ledger: list[Mapping[str, Any]], path: PathResult) -> None:
    if path.path_id in paths:
        raise KernelV6Error("duplicate path identity")
    paths[path.path_id] = path
    ledger.extend(path.ledger)


def _selection_event(
    *, phase: str, fold: str, family_id: str | None, configuration_id: str | None,
    selected: bool, score: float | None, valid: bool, failure_reason: str | None,
) -> Mapping[str, Any]:
    return _event(event_type="selection", phase=phase, fold=fold, family_id=family_id,
                  configuration_id=configuration_id, selected=selected, score=score,
                  valid=valid, failure_reason=failure_reason, turnover=0.0)


def execute_tournament_synthetic_v6(
    returns: np.ndarray, eligible_calendar: EligibleCalendarContract, *,
    asserted_schedules: Mapping[str, Any] | None = None,
) -> TournamentResult:
    """Execute one complete synthetic tournament using authenticated internal schedules."""
    assert_dependencies()
    contract = validate_eligible_calendar(eligible_calendar)
    matrix = np.asarray(returns, dtype=np.float64)
    if matrix.shape != (contract.n_returns, 6) or not np.isfinite(matrix).all():
        raise KernelV6Error("synthetic matrix must match authenticated N and contain six finite sleeves")
    outer, final, schedule_sha = generated_authenticated_schedules(contract, asserted_schedules)
    configurations = configuration_registry()
    registry = {item.configuration_id: item for item in configurations}
    by_family = {family: tuple(item for item in configurations if item.family_id == family) for family in FAMILY_IDS}
    paths: dict[str, PathResult] = {}
    ledger: list[Mapping[str, Any]] = []
    family_outer_configs: dict[str, list[str]] = {family: [] for family in FAMILY_IDS}
    family_outer_paths: dict[str, list[str]] = {family: [] for family in FAMILY_IDS}

    for outer_fold in outer["folds"]:
        fold_id = str(outer_fold["fold"])
        for family in FAMILY_IDS:
            candidates: dict[str, list[PathResult]] = {}
            for configuration in by_family[family]:
                candidate_paths: list[PathResult] = []
                for inner in outer_fold["inner_schedule_recomputed_for_this_outer_fold"]:
                    path = execute_path(
                        matrix, configuration, inner["validation_return_interval"],
                        estimation_stop=inner["estimation_return_interval"][1],
                        phase="outer_inner_candidate", fold=f"{fold_id}.{inner['fold']}",
                        date_labels=contract.date_labels,
                    )
                    _record_path(paths, ledger, path)
                    candidate_paths.append(path)
                candidates[configuration.configuration_id] = candidate_paths
            chosen, score, failure = _choose_configuration(candidates, registry)
            for configuration in by_family[family]:
                ledger.append(_selection_event(
                    phase="outer_inner_selection", fold=fold_id, family_id=family,
                    configuration_id=configuration.configuration_id,
                    selected=configuration.configuration_id == chosen, score=(score if configuration.configuration_id == chosen else None),
                    valid=chosen is not None, failure_reason=failure,
                ))
            if chosen is None:
                family_outer_configs[family].append(NO_VALID_CONFIGURATION)
                continue
            outer_path = execute_path(
                matrix, registry[chosen], outer_fold["outer_validation_return_interval"],
                estimation_stop=outer_fold["outer_training_return_interval"][1],
                phase="outer_validation", fold=fold_id, date_labels=contract.date_labels,
            )
            _record_path(paths, ledger, outer_path)
            if outer_path.valid:
                family_outer_configs[family].append(chosen)
                family_outer_paths[family].append(outer_path.path_id)
            else:
                family_outer_configs[family].append(NO_VALID_CONFIGURATION)
            ledger.append(_selection_event(
                phase="outer_fold_result", fold=fold_id, family_id=family,
                configuration_id=chosen, selected=outer_path.valid,
                score=certainty_equivalent(outer_path.net_returns) if outer_path.valid else None,
                valid=outer_path.valid, failure_reason=outer_path.failure_reason,
            ))

    family_results: dict[str, FamilyResult] = {}
    family_candidates: list[tuple[float, int, str]] = []
    for family in FAMILY_IDS:
        complete = len(family_outer_configs[family]) == 5 and len(family_outer_paths[family]) == 5
        reason = None if complete else "incomplete-five-fold-family-procedure"
        score = None
        if complete:
            score = float(np.median([certainty_equivalent(paths[path_id].net_returns) for path_id in family_outer_paths[family]]))
            family_candidates.append((-score, FAMILY_COMPLEXITY_RANK[family], family))
        family_results[family] = FamilyResult(
            family, complete, score, tuple(family_outer_configs[family]),
            tuple(family_outer_paths[family]), reason,
        )
        ledger.append(_selection_event(
            phase="family_scoring", fold="all-5", family_id=family,
            configuration_id=None, selected=False, score=score, valid=complete,
            failure_reason=reason,
        ))
    if not family_candidates:
        ledger.append(_selection_event(
            phase="family_freeze", fold="all-5", family_id=None,
            configuration_id=None, selected=False, score=None, valid=False,
            failure_reason="no-valid-family",
        ))
        return TournamentResult(False, contract.n_returns, schedule_sha, MappingProxyType(family_results),
                                None, None, None, MappingProxyType(paths), tuple(ledger), "no-valid-family")
    winning_score, _, winner = min(family_candidates)
    for family in FAMILY_IDS:
        ledger.append(_selection_event(
            phase="family_freeze", fold="all-5", family_id=family,
            configuration_id=None, selected=family == winner,
            score=family_results[family].score, valid=family_results[family].valid,
            failure_reason=family_results[family].failure_reason,
        ))

    final_candidates: dict[str, list[PathResult]] = {}
    for configuration in by_family[winner]:
        candidate_paths = []
        for fold in final["folds"]:
            path = execute_path(
                matrix, configuration, fold["outer_validation_return_interval"],
                estimation_stop=fold["outer_training_return_interval"][1],
                phase="final_candidate", fold=str(fold["fold"]), date_labels=contract.date_labels,
            )
            _record_path(paths, ledger, path)
            candidate_paths.append(path)
        final_candidates[configuration.configuration_id] = candidate_paths
    chosen, score, failure = _choose_configuration(final_candidates, registry)
    for configuration in by_family[winner]:
        ledger.append(_selection_event(
            phase="final_configuration_freeze", fold="all-2", family_id=winner,
            configuration_id=configuration.configuration_id,
            selected=configuration.configuration_id == chosen,
            score=score if configuration.configuration_id == chosen else None,
            valid=chosen is not None, failure_reason=failure,
        ))
    if chosen is None:
        return TournamentResult(False, contract.n_returns, schedule_sha, MappingProxyType(family_results),
                                winner, None, None, MappingProxyType(paths), tuple(ledger), "winning-family-no-valid-final-configuration")
    holdout = execute_path(
        matrix, registry[chosen], outer["holdout_return_cell_interval"],
        estimation_stop=outer["champion_freeze_boundary"], phase="synthetic_holdout",
        fold="holdout", date_labels=contract.date_labels,
    )
    _record_path(paths, ledger, holdout)
    ledger.append(_selection_event(
        phase="synthetic_holdout_result", fold="holdout", family_id=winner,
        configuration_id=chosen, selected=holdout.valid,
        score=certainty_equivalent(holdout.net_returns) if holdout.valid else None,
        valid=holdout.valid, failure_reason=holdout.failure_reason,
    ))
    return TournamentResult(
        holdout.valid, contract.n_returns, schedule_sha, MappingProxyType(family_results),
        winner, chosen, holdout.path_id, MappingProxyType(paths), tuple(ledger),
        holdout.failure_reason,
    )


def execute_tournament_batch_v6(
    matrices: Iterable[np.ndarray], calendars: Iterable[EligibleCalendarContract], *,
    fail_fast: bool = False,
) -> BatchResult:
    """Calibration-oriented batching surface; it makes no runtime-feasibility claim."""
    matrix_items = tuple(matrices)
    calendar_items = tuple(calendars)
    if len(matrix_items) != len(calendar_items):
        raise KernelV6Error("batch matrices and calendars must have identical lengths")
    results: list[TournamentResult | None] = []
    failures: list[str | None] = []
    for matrix, contract in zip(matrix_items, calendar_items, strict=True):
        try:
            results.append(execute_tournament_synthetic_v6(matrix, contract))
            failures.append(None)
        except KernelV6Error as exc:
            if fail_fast:
                raise
            results.append(None)
            failures.append(str(exc))
    return BatchResult(tuple(results), tuple(failures))


def runtime_semantics_manifest() -> dict[str, Any]:
    registry = configuration_registry()
    return {
        "manifest_version": "strategic-tournament-v6-runtime:v1",
        "ordered_sleeves": list(ORDERED_SLEEVES),
        "family_ids": list(FAMILY_IDS),
        "family_complexity_rank": dict(FAMILY_COMPLEXITY_RANK),
        "configuration_ids": [item.configuration_id for item in registry],
        "configuration_parameters": [dict(item.parameters) for item in registry],
        "bounds": BOUNDS.tolist(), "initial_holdings": INITIAL_HOLDINGS.tolist(),
        "fixed_policies": {key: value.tolist() for key, value in FIXED_POLICIES.items()},
        "stresses": {key: {"returns": shock.tolist(), "maximum_loss": limit} for key, (shock, limit) in STRESSES.items()},
        "outer_parameters": dict(OUTER_PARAMETERS), "final_fixed_parameters": dict(FINAL_FIXED_PARAMETERS),
        "final_effective_lookback_rule": "N_minus_64",
        "required_outer_folds": 5, "required_final_folds": 2,
        "cost_rate": ONE_WAY_COST_RATE, "projection_tolerance": PROJECTION_TOLERANCE,
        "projection_max_iterations": PROJECTION_MAX_ITERATIONS,
        "projection_algorithm": "Dykstra_with_exact_component_projections",
        "bounded_simplex_algorithm": "KKT_clipping_threshold_160_step_bisection",
        "numpy_version": REQUIRED_NUMPY_VERSION,
        "ledger_schema": list(_event().keys()),
        "no_valid_configuration_token": NO_VALID_CONFIGURATION,
    }


def runtime_semantics_sha256() -> str:
    return _canonical_sha(runtime_semantics_manifest())


__all__ = [
    "BatchResult", "Configuration", "EligibleCalendarContract", "FAMILY_IDS",
    "FamilyResult", "FIXED_POLICIES", "INITIAL_HOLDINGS", "KernelV6Error",
    "ORDERED_SLEEVES", "PathResult", "REQUIRED_NUMPY_VERSION", "TournamentResult",
    "assert_dependencies", "authenticate_eligible_calendar", "certainty_equivalent",
    "configuration_registry", "estimate_target", "execute_path",
    "execute_tournament_batch_v6", "execute_tournament_synthetic_v6",
    "generated_authenticated_schedules", "project_bounded_simplex", "project_target",
    "runtime_semantics_manifest", "runtime_semantics_sha256", "validate_eligible_calendar",
]
