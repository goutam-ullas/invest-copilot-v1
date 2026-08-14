"""Results-blind strategic tournament v7 synthetic execution kernel."""

from __future__ import annotations

import concurrent.futures
import functools
import hashlib
import inspect
import json
import math
import marshal
import time
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from app.fund_policy import strategic_tournament_kernel_v6 as _v6


ORDERED_SLEEVES = _v6.ORDERED_SLEEVES
FAMILY_IDS = _v6.FAMILY_IDS
REQUIRED_NUMPY_VERSION = _v6.REQUIRED_NUMPY_VERSION
NO_VALID_CONFIGURATION = _v6.NO_VALID_CONFIGURATION
BOUNDS = _v6.BOUNDS
INITIAL_HOLDINGS = _v6.INITIAL_HOLDINGS
FIXED_POLICIES = _v6.FIXED_POLICIES
STRESSES = _v6.STRESSES
OUTER_PARAMETERS = _v6.OUTER_PARAMETERS
FINAL_FIXED_PARAMETERS = _v6.FINAL_FIXED_PARAMETERS
FAMILY_COMPLEXITY_RANK = _v6.FAMILY_COMPLEXITY_RANK
ONE_WAY_COST_RATE = _v6.ONE_WAY_COST_RATE
PROJECTION_PRIMAL_TOLERANCE = 1e-11
PROJECTION_ITERATE_TOLERANCE = 1e-11
PROJECTION_CORRECTION_TOLERANCE = 1e-11
PROJECTION_MAX_ITERATIONS = 20_000
FOLD_V4_MODULE_PATH = Path("services/api/app/fund_policy/calendar_fold_contract_v4.py")
FOLD_V4_MODULE_SHA256 = "67e061e158fd6241da955119cf166fb3745007c5e8b5c7e650c23b46d9c56a8a"
FOLD_V4_SCHEDULER_SOURCE_SHA256 = "9fb14f0d2b277e6f67fe271cb9239fd52ae64aee2bd39a0a15eb991e7c375bfc"
FOLD_V4_SCHEDULER_CODE_SHA256 = "8c1cb9620065f0e6e79290189e500c3c9504e65dc9edabf1886919177141ebd9"
V6_TRANSITIVE_KERNEL_SHA256 = "5c0f7f5596eb79b4958bb815b10e961963b95910d7a861a14e766a9106be7dd2"
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
EXPECTED_BATCH_ERRORS = (
    ValueError, TypeError, OverflowError, FloatingPointError, np.linalg.LinAlgError,
)

EligibleCalendarContract = _v6.EligibleCalendarContract
Configuration = _v6.Configuration
PathResult = _v6.PathResult
FamilyResult = _v6.FamilyResult
TournamentResult = _v6.TournamentResult


class KernelV7Error(ValueError):
    """Fail-closed v7 input or execution error."""


@dataclass(frozen=True)
class ProjectionCertificate:
    iterations: int
    primal_violation: float
    iterate_residual: float
    correction_residual: float


@dataclass
class ReplayWorkspace:
    matrix: np.ndarray
    cache_enabled: bool = True

    def __post_init__(self) -> None:
        self.moments_cache: dict[tuple[int, int, float, float], tuple[np.ndarray, np.ndarray]] = {}
        self.projection_cache: dict[tuple[bytes, bytes], np.ndarray] = {}
        self.moment_hits = 0
        self.moment_misses = 0
        self.projection_hits = 0
        self.projection_misses = 0


@dataclass(frozen=True)
class BatchResult:
    results: tuple[TournamentResult | None, ...]
    failures: tuple[str | None, ...]


@dataclass(frozen=True)
class CalibrationRecord:
    index: int
    valid: bool
    frozen_family_id: str | None
    final_configuration_id: str | None
    schedule_sha256: str | None
    replay_sha256: str | None
    failure: str | None


@dataclass(frozen=True)
class CalibrationBatchResult:
    records: tuple[CalibrationRecord, ...]
    elapsed_seconds: float
    workers: int
    parallel_backend: str


def assert_dependencies() -> None:
    try:
        _v6.assert_dependencies()
    except _v6.KernelV6Error as exc:
        raise KernelV7Error(str(exc)) from exc


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def verify_fold_v4_runtime(*, repo_root: Path = REPOSITORY_ROOT) -> None:
    from app.fund_policy import calendar_fold_contract_v4 as fold_v4

    expected_path = (repo_root / FOLD_V4_MODULE_PATH).resolve()
    actual_path = Path(inspect.getsourcefile(fold_v4.strategic_schedule) or "").resolve()
    if expected_path != actual_path or not expected_path.is_file() or expected_path.is_symlink():
        raise KernelV7Error("fold-v4 scheduler path identity failed")
    if _sha256(expected_path) != FOLD_V4_MODULE_SHA256:
        raise KernelV7Error("fold-v4 module bytes drifted")
    try:
        source_digest = hashlib.sha256(inspect.getsource(fold_v4.strategic_schedule).encode("utf-8")).hexdigest()
        code_digest = hashlib.sha256(marshal.dumps(fold_v4.strategic_schedule.__code__)).hexdigest()
    except (OSError, TypeError, ValueError, AttributeError) as exc:
        raise KernelV7Error("fold-v4 scheduler implementation is not inspectable") from exc
    if source_digest != FOLD_V4_SCHEDULER_SOURCE_SHA256 or code_digest != FOLD_V4_SCHEDULER_CODE_SHA256:
        raise KernelV7Error("fold-v4 scheduler implementation identity failed")


def authenticate_eligible_calendar(
    date_labels: Sequence[str], *, source_kind: str, source_artifact_sha256: str,
) -> EligibleCalendarContract:
    try:
        return _v6.authenticate_eligible_calendar(
            date_labels, source_kind=source_kind, source_artifact_sha256=source_artifact_sha256,
        )
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(str(exc)) from exc


def validate_eligible_calendar(contract: EligibleCalendarContract) -> EligibleCalendarContract:
    try:
        return _v6.validate_eligible_calendar(contract)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(str(exc)) from exc


def configuration_registry() -> tuple[Configuration, ...]:
    try:
        return _v6.configuration_registry()
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(str(exc)) from exc


def project_bounded_simplex(raw: Sequence[float], lower: Sequence[float], upper: Sequence[float]) -> np.ndarray:
    try:
        return _v6.project_bounded_simplex(raw, lower, upper)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(str(exc)) from exc


def _primal_violation(weights: np.ndarray, previous: np.ndarray) -> float:
    violations = [
        abs(float(weights.sum()) - 1.0),
        float(np.max(np.maximum(BOUNDS[:, 0] - weights, 0.0))),
        float(np.max(np.maximum(weights - BOUNDS[:, 1], 0.0))),
        max(float(weights[0] + weights[3] - 0.30), 0.0),
        max(float(0.25 - weights[1] - weights[4] - weights[5]), 0.0),
        max(float(np.max(np.abs(weights - previous)) - 0.15), 0.0),
        max(0.5 * float(np.abs(weights - previous).sum()) - 0.25, 0.0),
        max(float(weights @ weights) - 0.35, 0.0),
    ]
    violations.extend(max(float(-limit - weights @ shock), 0.0) for shock, limit in STRESSES.values())
    return max(violations)


def project_target_with_certificate(
    raw: Sequence[float], previous: Sequence[float], *, workspace: ReplayWorkspace | None = None,
) -> tuple[np.ndarray, ProjectionCertificate]:
    value = np.asarray(raw, dtype=np.float64)
    prior = np.asarray(previous, dtype=np.float64)
    if value.shape != (6,) or prior.shape != (6,) or not np.isfinite(value).all() or not np.isfinite(prior).all():
        raise KernelV7Error("projection inputs must be finite six-vectors")
    cache_key = (value.tobytes(), prior.tobytes())
    if workspace is not None and workspace.cache_enabled and cache_key in workspace.projection_cache:
        workspace.projection_hits += 1
        cached = workspace.projection_cache[cache_key].copy()
        return cached, ProjectionCertificate(0, _primal_violation(cached, prior), 0.0, 0.0)
    if workspace is not None:
        workspace.projection_misses += 1
    operators = _v6._projection_operators(prior)
    corrections = [np.zeros(6, dtype=np.float64) for _ in operators]
    current = value.copy()
    iterate_residual = math.inf
    correction_residual = math.inf
    primal = math.inf
    for iteration in range(1, PROJECTION_MAX_ITERATIONS + 1):
        old_current = current.copy()
        old_corrections = [correction.copy() for correction in corrections]
        for index, operator in enumerate(operators):
            corrected = current + corrections[index]
            projected = operator(corrected)
            corrections[index] = corrected - projected
            current = projected
        iterate_residual = float(np.max(np.abs(current - old_current)))
        correction_residual = max(
            float(np.max(np.abs(correction - old_corrections[index])))
            for index, correction in enumerate(corrections)
        )
        primal = _primal_violation(current, prior)
        if (
            primal <= PROJECTION_PRIMAL_TOLERANCE
            and iterate_residual <= PROJECTION_ITERATE_TOLERANCE
            and correction_residual <= PROJECTION_CORRECTION_TOLERANCE
        ):
            certificate = ProjectionCertificate(iteration, primal, iterate_residual, correction_residual)
            if workspace is not None and workspace.cache_enabled:
                workspace.projection_cache[cache_key] = current.copy()
            return current, certificate
    raise KernelV7Error(
        "Dykstra projection failed convergence certificate: "
        f"primal={primal:.3e}, iterate={iterate_residual:.3e}, correction={correction_residual:.3e}"
    )


def project_target(
    raw: Sequence[float], previous: Sequence[float], *, workspace: ReplayWorkspace | None = None,
) -> np.ndarray:
    return project_target_with_certificate(raw, previous, workspace=workspace)[0]


def _moments(
    rows: np.ndarray, parameters: Mapping[str, Any], *, workspace: ReplayWorkspace | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    lookback = int(parameters.get("lookback_months", len(rows)))
    alpha = float(parameters.get("covariance_shrinkage", 0.0))
    beta = float(parameters.get("mean_shrinkage", 0.0))
    key = (len(rows), lookback, alpha, beta)
    if workspace is not None and workspace.cache_enabled and key in workspace.moments_cache:
        workspace.moment_hits += 1
        mean, covariance = workspace.moments_cache[key]
        return mean.copy(), covariance.copy()
    if workspace is not None:
        workspace.moment_misses += 1
    if len(rows) < lookback:
        raise KernelV7Error("insufficient estimation rows")
    sample = rows[-lookback:]
    mean = sample.mean(axis=0)
    covariance = np.cov(sample, rowvar=False, ddof=1)
    if covariance.shape != (6, 6) or not np.isfinite(covariance).all():
        raise KernelV7Error("invalid covariance")
    covariance = (1.0 - alpha) * covariance + alpha * np.diag(np.diag(covariance)) + np.eye(6) * 1e-10
    mean = (1.0 - beta) * mean + beta * np.full(6, float(mean.mean()))
    if workspace is not None and workspace.cache_enabled:
        workspace.moments_cache[key] = (mean.copy(), covariance.copy())
    return mean, covariance


def _projected_optimize(
    objective_gradient: Any, initial: np.ndarray, previous: np.ndarray, *,
    step_size: float, workspace: ReplayWorkspace | None,
) -> np.ndarray:
    weights = project_target(initial, previous, workspace=workspace)
    for iteration in range(100):
        gradient = np.asarray(objective_gradient(weights), dtype=np.float64)
        if gradient.shape != (6,) or not np.isfinite(gradient).all():
            raise KernelV7Error("optimizer emitted invalid gradient")
        candidate = project_target(
            weights - step_size / math.sqrt(iteration + 1.0) * gradient,
            previous, workspace=workspace,
        )
        if float(np.max(np.abs(candidate - weights))) <= 1e-4:
            return candidate
        weights = candidate
    raise KernelV7Error("deterministic optimizer did not converge")


def estimate_target(
    configuration: Configuration, estimation_rows: np.ndarray, previous: Sequence[float], *,
    workspace: ReplayWorkspace | None = None,
) -> np.ndarray:
    assert_dependencies()
    try:
        rows = np.asarray(estimation_rows, dtype=np.float64)
        prior = np.asarray(previous, dtype=np.float64)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(f"target input conversion failed: {exc}") from exc
    if rows.ndim != 2 or rows.shape[1:] != (6,) or not np.isfinite(rows).all():
        raise KernelV7Error("estimation matrix must be finite T-by-6")
    mean, covariance = _moments(rows, configuration.parameters, workspace=workspace)
    volatility = np.sqrt(np.maximum(np.diag(covariance), 1e-12))

    def admit(target: np.ndarray) -> np.ndarray:
        variance = float(target @ covariance @ target)
        if variance <= 0.0 or not math.isfinite(variance):
            raise KernelV7Error("invalid ex-ante portfolio variance")
        shares = target * (covariance @ target) / variance
        if float(np.max(np.abs(shares))) > 0.50 + 2e-9:
            raise KernelV7Error("ex-ante risk-contribution gate failed")
        return target

    family = configuration.family_id
    if family == "fixed_policy":
        return admit(project_target(FIXED_POLICIES[str(configuration.parameters["member_id"])], prior, workspace=workspace))
    if family == "inverse_volatility":
        raw = 1.0 / volatility
        return admit(project_target(raw / raw.sum(), prior, workspace=workspace))
    try:
        inverse_covariance_one = np.linalg.solve(covariance, np.ones(6))
        minimum_variance_start = inverse_covariance_one / float(inverse_covariance_one.sum())
        spectral_radius = max(float(np.linalg.eigvalsh(covariance).max()), 1e-10)
        if family == "minimum_variance":
            return admit(_projected_optimize(
                lambda w: 2.0 * covariance @ w, minimum_variance_start, prior,
                step_size=0.95 / (2.0 * spectral_radius), workspace=workspace,
            ))
        if family == "shrunk_mean_variance":
            risk = float(configuration.parameters["risk_aversion"])
            start = np.linalg.solve(risk * covariance, mean)
            return admit(_projected_optimize(
                lambda w: risk * covariance @ w - mean, start, prior,
                step_size=0.95 / (risk * spectral_radius), workspace=workspace,
            ))
        if family == "ellipsoidal_robust_mean_variance":
            risk = float(configuration.parameters["risk_aversion"])
            radius = float(configuration.parameters["uncertainty_radius"])
            uncertainty = np.diag(np.maximum(np.diag(covariance) / len(rows), 1e-12))
            def gradient(w: np.ndarray) -> np.ndarray:
                scale = math.sqrt(max(float(w @ uncertainty @ w), 1e-18))
                return risk * covariance @ w - mean + radius * (uncertainty @ w) / scale
            start = np.linalg.solve(risk * covariance + radius * uncertainty, mean)
            return admit(_projected_optimize(
                gradient, start, prior, step_size=0.10 / (risk * spectral_radius), workspace=workspace,
            ))
        if family == "maximum_diversification":
            def gradient(w: np.ndarray) -> np.ndarray:
                variance = max(float(w @ covariance @ w), 1e-18)
                numerator = float(volatility @ w)
                return -(volatility / math.sqrt(variance) - numerator * (covariance @ w) / variance ** 1.5)
            raw = np.linalg.solve(covariance, volatility)
            raw = np.maximum(raw, 1e-12)
            return admit(_projected_optimize(
                gradient, raw / raw.sum(), prior, step_size=1e-5, workspace=workspace,
            ))
    except (np.linalg.LinAlgError, FloatingPointError, OverflowError, ValueError) as exc:
        raise KernelV7Error(f"optimizer numerical failure: {exc}") from exc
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
            raise KernelV7Error("ERC coordinate solver did not converge")
        return admit(project_target(x / float(x.sum()), prior, workspace=workspace))
    raise KernelV7Error(f"unknown family: {family}")


def certainty_equivalent(net_returns: Sequence[float]) -> float:
    try:
        return _v6.certainty_equivalent(net_returns)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(str(exc)) from exc


def _event(**values: Any) -> Mapping[str, Any]:
    return _v6._event(**values)


def execute_path(
    returns: np.ndarray, configuration: Configuration, interval: Sequence[int], *,
    estimation_stop: int, phase: str, fold: str, date_labels: Sequence[str],
    workspace: ReplayWorkspace | None = None,
) -> PathResult:
    try:
        matrix = np.asarray(returns, dtype=np.float64)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(f"return matrix conversion failed: {exc}") from exc
    if isinstance(interval, (str, bytes)) or not isinstance(interval, Sequence) or len(interval) != 2:
        raise KernelV7Error("path interval must contain exactly two integers")
    start, stop = interval
    if type(start) is not int or type(stop) is not int:
        raise KernelV7Error("path interval boundaries must be integers")
    try:
        labels = _v6._validate_date_labels(date_labels)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(str(exc)) from exc
    if matrix.ndim != 2 or matrix.shape[1:] != (6,) or not np.isfinite(matrix).all():
        raise KernelV7Error("return matrix must be finite T-by-6")
    if len(labels) != len(matrix) or start < 0 or stop > len(matrix) or start >= stop or not 0 <= estimation_stop <= start:
        raise KernelV7Error("path matrix, labels, interval, or estimation boundary is invalid")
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
                holdings = estimate_target(
                    configuration, matrix[:information_stop], holdings, workspace=workspace,
                )
                turnover = 0.5 * float(np.abs(holdings - pretrade).sum())
                cost = turnover * ONE_WAY_COST_RATE
            except EXPECTED_BATCH_ERRORS as exc:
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


def _candidate_status(paths: Sequence[PathResult]) -> tuple[bool, float | None, str | None]:
    if not paths:
        return False, None, "candidate-has-no-paths"
    failed = next((path.failure_reason or "invalid-candidate-path" for path in paths if not path.valid), None)
    if failed is not None:
        return False, None, failed
    return True, float(np.median([certainty_equivalent(path.net_returns) for path in paths])), None


def _choose_configuration(
    candidates: Mapping[str, Sequence[PathResult]], registry: Mapping[str, Configuration],
) -> tuple[str | None, float | None, str | None]:
    scored: list[tuple[float, int, str]] = []
    for configuration_id, paths in candidates.items():
        valid, score, _ = _candidate_status(paths)
        if valid and score is not None:
            scored.append((-score, registry[configuration_id].complexity_rank, configuration_id))
    if not scored:
        return None, None, "no-valid-config"
    negative_score, _, configuration_id = min(scored)
    return configuration_id, -negative_score, None


@functools.lru_cache(maxsize=16)
def _cached_schedule_bytes(n_returns: int) -> tuple[bytes, bytes, str]:
    from app.fund_policy.calendar_fold_contract_v4 import strategic_fold_count, strategic_schedule

    available = strategic_fold_count(n_returns=n_returns, **{key: OUTER_PARAMETERS[key] for key in (
        "effective_lookback", "inner_folds", "inner_validation", "outer_validation",
        "outer_step", "holdout_return_months", "inner_label_overlap_purge",
        "inner_publication_gap", "outer_label_overlap_purge", "outer_publication_gap",
        "pre_holdout_seal",
    )})
    if available < 5:
        raise KernelV7Error(f"authenticated eligible calendar supports {available} of 5 required outer folds")
    outer = strategic_schedule(n_returns=n_returns, **dict(OUTER_PARAMETERS))
    final = strategic_schedule(n_returns=n_returns, effective_lookback=n_returns - 64, **dict(FINAL_FIXED_PARAMETERS))
    outer_bytes = json.dumps(outer, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    final_bytes = json.dumps(final, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return outer_bytes, final_bytes, _canonical_sha({"outer": outer, "final": final})


def generated_authenticated_schedules(
    contract: EligibleCalendarContract, asserted_schedules: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    verify_fold_v4_runtime()
    authenticated = validate_eligible_calendar(contract)
    outer_bytes, final_bytes, schedule_sha = _cached_schedule_bytes(authenticated.n_returns)
    outer = json.loads(outer_bytes)
    final = json.loads(final_bytes)
    if asserted_schedules is not None:
        if not isinstance(asserted_schedules, Mapping) or set(asserted_schedules) != {"outer", "final", "sha256"}:
            raise KernelV7Error("asserted schedules have invalid schema")
        if asserted_schedules["outer"] != outer or asserted_schedules["final"] != final or asserted_schedules["sha256"] != schedule_sha:
            raise KernelV7Error("caller-supplied schedule assertion differs from authenticated fold-v4 generation")
    return outer, final, schedule_sha


def _selection_event(
    *, phase: str, fold: str, family_id: str | None, configuration_id: str | None,
    selected: bool, score: float | None, valid: bool, failure_reason: str | None,
) -> Mapping[str, Any]:
    return _event(event_type="selection", phase=phase, fold=fold, family_id=family_id,
                  configuration_id=configuration_id, selected=selected, score=score,
                  valid=valid, failure_reason=failure_reason, turnover=0.0)


def _record_path(paths: dict[str, PathResult], ledger: list[Mapping[str, Any]], path: PathResult) -> None:
    if path.path_id in paths:
        raise KernelV7Error("duplicate path identity")
    paths[path.path_id] = path
    ledger.extend(path.ledger)


def execute_tournament_synthetic_v7(
    returns: np.ndarray, eligible_calendar: EligibleCalendarContract, *,
    asserted_schedules: Mapping[str, Any] | None = None, cache_enabled: bool = True,
) -> TournamentResult:
    assert_dependencies()
    contract = validate_eligible_calendar(eligible_calendar)
    try:
        matrix = np.asarray(returns, dtype=np.float64)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(f"synthetic matrix conversion failed: {exc}") from exc
    if matrix.shape != (contract.n_returns, 6) or not np.isfinite(matrix).all():
        raise KernelV7Error("synthetic matrix must match authenticated N and contain six finite sleeves")
    outer, final, schedule_sha = generated_authenticated_schedules(contract, asserted_schedules)
    workspace = ReplayWorkspace(matrix, cache_enabled=cache_enabled)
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
                candidate_paths = []
                for inner in outer_fold["inner_schedule_recomputed_for_this_outer_fold"]:
                    path = execute_path(
                        matrix, configuration, inner["validation_return_interval"],
                        estimation_stop=inner["estimation_return_interval"][1],
                        phase="outer_inner_candidate", fold=f"{fold_id}.{inner['fold']}",
                        date_labels=contract.date_labels, workspace=workspace,
                    )
                    _record_path(paths, ledger, path)
                    candidate_paths.append(path)
                candidates[configuration.configuration_id] = candidate_paths
            chosen, _, failure = _choose_configuration(candidates, registry)
            for configuration in by_family[family]:
                candidate_valid, candidate_score, candidate_failure = _candidate_status(candidates[configuration.configuration_id])
                ledger.append(_selection_event(
                    phase="outer_inner_selection", fold=fold_id, family_id=family,
                    configuration_id=configuration.configuration_id,
                    selected=configuration.configuration_id == chosen,
                    score=candidate_score, valid=candidate_valid,
                    failure_reason=candidate_failure,
                ))
            if chosen is None:
                family_outer_configs[family].append(NO_VALID_CONFIGURATION)
                continue
            outer_path = execute_path(
                matrix, registry[chosen], outer_fold["outer_validation_return_interval"],
                estimation_stop=outer_fold["outer_training_return_interval"][1],
                phase="outer_validation", fold=fold_id, date_labels=contract.date_labels,
                workspace=workspace,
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
    _, _, winner = min(family_candidates)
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
                phase="final_candidate", fold=str(fold["fold"]),
                date_labels=contract.date_labels, workspace=workspace,
            )
            _record_path(paths, ledger, path)
            candidate_paths.append(path)
        final_candidates[configuration.configuration_id] = candidate_paths
    chosen, _, failure = _choose_configuration(final_candidates, registry)
    for configuration in by_family[winner]:
        candidate_valid, candidate_score, candidate_failure = _candidate_status(final_candidates[configuration.configuration_id])
        ledger.append(_selection_event(
            phase="final_configuration_freeze", fold="all-2", family_id=winner,
            configuration_id=configuration.configuration_id,
            selected=configuration.configuration_id == chosen,
            score=candidate_score, valid=candidate_valid,
            failure_reason=candidate_failure,
        ))
    if chosen is None:
        return TournamentResult(False, contract.n_returns, schedule_sha, MappingProxyType(family_results),
                                winner, None, None, MappingProxyType(paths), tuple(ledger),
                                failure or "winning-family-no-valid-final-configuration")
    holdout = execute_path(
        matrix, registry[chosen], outer["holdout_return_cell_interval"],
        estimation_stop=outer["champion_freeze_boundary"], phase="synthetic_holdout",
        fold="holdout", date_labels=contract.date_labels, workspace=workspace,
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


def _normalize_expected_error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def execute_tournament_batch_v7(
    matrices: Iterable[np.ndarray], calendars: Iterable[EligibleCalendarContract], *,
    fail_fast: bool = False, cache_enabled: bool = True,
) -> BatchResult:
    try:
        matrix_items = tuple(matrices)
        calendar_items = tuple(calendars)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(f"batch materialization failed: {exc}") from exc
    if len(matrix_items) != len(calendar_items):
        raise KernelV7Error("batch matrices and calendars must have identical lengths")
    results: list[TournamentResult | None] = []
    failures: list[str | None] = []
    for matrix, contract in zip(matrix_items, calendar_items, strict=True):
        try:
            results.append(execute_tournament_synthetic_v7(matrix, contract, cache_enabled=cache_enabled))
            failures.append(None)
        except EXPECTED_BATCH_ERRORS as exc:
            if fail_fast:
                if isinstance(exc, KernelV7Error):
                    raise
                raise KernelV7Error(_normalize_expected_error(exc)) from exc
            results.append(None)
            failures.append(_normalize_expected_error(exc))
    return BatchResult(tuple(results), tuple(failures))


def _replay_digest(result: TournamentResult) -> str:
    material = [
        [event["event_type"], event["phase"], event["fold"], event["family_id"],
         event["configuration_id"], event["path_id"], event["month_index"],
         event["selected"], event["valid"], event["failure_reason"]]
        for event in result.ledger
    ]
    return _canonical_sha(material)


def _calibration_worker(payload: tuple[int, np.ndarray, EligibleCalendarContract, bool]) -> CalibrationRecord:
    index, matrix, calendar_contract, cache_enabled = payload
    try:
        result = execute_tournament_synthetic_v7(matrix, calendar_contract, cache_enabled=cache_enabled)
        return CalibrationRecord(
            index, result.valid, result.frozen_family_id, result.final_configuration_id,
            result.schedule_sha256, _replay_digest(result), result.failure_reason,
        )
    except EXPECTED_BATCH_ERRORS as exc:
        return CalibrationRecord(index, False, None, None, None, None, _normalize_expected_error(exc))


def execute_calibration_batch_v7(
    matrices: Sequence[np.ndarray], calendars: Sequence[EligibleCalendarContract], *,
    workers: int = 1, parallel_backend: str = "process", cache_enabled: bool = True,
    maximum_batch_size: int = 256,
) -> CalibrationBatchResult:
    """Bounded compact-record calibration API using the exact single-replay executor."""
    if isinstance(matrices, (str, bytes)) or isinstance(calendars, (str, bytes)):
        raise KernelV7Error("calibration inputs must be sequences")
    if len(matrices) != len(calendars) or not 0 <= len(matrices) <= maximum_batch_size:
        raise KernelV7Error("calibration batch length is mismatched or exceeds its resource bound")
    if type(workers) is not int or not 1 <= workers <= min(32, max(1, maximum_batch_size)):
        raise KernelV7Error("calibration worker count is invalid")
    if parallel_backend not in {"serial", "process"}:
        raise KernelV7Error("calibration backend must be serial or process")
    payloads = tuple((index, matrix, contract, cache_enabled) for index, (matrix, contract) in enumerate(zip(matrices, calendars, strict=True)))
    started = time.perf_counter()
    if workers == 1 or parallel_backend == "serial" or len(payloads) < 2:
        records = tuple(_calibration_worker(payload) for payload in payloads)
        backend = "serial"
        used_workers = 1
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as executor:
            records = tuple(executor.map(_calibration_worker, payloads, chunksize=1))
        backend = "process"
        used_workers = workers
    return CalibrationBatchResult(records, time.perf_counter() - started, used_workers, backend)


def benchmark_candidate_independent_cache_v7(
    matrix: np.ndarray, *, repeats: int = 2_000,
) -> dict[str, Any]:
    """Benchmark exact repeated moment work with and without the replay cache."""
    try:
        values = np.asarray(matrix, dtype=np.float64)
    except EXPECTED_BATCH_ERRORS as exc:
        raise KernelV7Error(f"benchmark matrix conversion failed: {exc}") from exc
    if values.ndim != 2 or values.shape[1:] != (6,) or len(values) < 60 or not np.isfinite(values).all():
        raise KernelV7Error("benchmark matrix must be finite T-by-6 with at least 60 rows")
    if type(repeats) is not int or not 10 <= repeats <= 100_000:
        raise KernelV7Error("benchmark repeats outside resource bounds")
    parameters = {"lookback_months": 60, "covariance_shrinkage": 0.75, "mean_shrinkage": 0.9}
    uncached = ReplayWorkspace(values, cache_enabled=False)
    started = time.perf_counter()
    uncached_result = None
    for _ in range(repeats):
        uncached_result = _moments(values, parameters, workspace=uncached)
    uncached_seconds = time.perf_counter() - started
    cached = ReplayWorkspace(values, cache_enabled=True)
    started = time.perf_counter()
    cached_result = None
    for _ in range(repeats):
        cached_result = _moments(values, parameters, workspace=cached)
    cached_seconds = time.perf_counter() - started
    assert uncached_result is not None and cached_result is not None
    equivalent = np.array_equal(uncached_result[0], cached_result[0]) and np.array_equal(uncached_result[1], cached_result[1])
    return {
        "repeats": repeats, "uncached_seconds": uncached_seconds,
        "cached_seconds": cached_seconds,
        "speedup": uncached_seconds / max(cached_seconds, 1e-12),
        "exact_result_equivalence": bool(equivalent),
        "cache_hits": cached.moment_hits, "cache_misses": cached.moment_misses,
    }


def runtime_semantics_manifest() -> dict[str, Any]:
    base = _v6.runtime_semantics_manifest()
    base.update({
        "manifest_version": "strategic-tournament-v7-runtime:v1",
        "projection_algorithm": "Dykstra_exact_components_primal_iterate_and_correction_certificate",
        "projection_primal_tolerance": PROJECTION_PRIMAL_TOLERANCE,
        "projection_iterate_tolerance": PROJECTION_ITERATE_TOLERANCE,
        "projection_correction_tolerance": PROJECTION_CORRECTION_TOLERANCE,
        "projection_max_iterations": PROJECTION_MAX_ITERATIONS,
        "fold_v4_module_path": str(FOLD_V4_MODULE_PATH),
        "fold_v4_module_sha256": FOLD_V4_MODULE_SHA256,
        "fold_v4_scheduler_source_sha256": FOLD_V4_SCHEDULER_SOURCE_SHA256,
        "fold_v4_scheduler_code_sha256": FOLD_V4_SCHEDULER_CODE_SHA256,
        "v6_transitive_kernel_sha256": V6_TRANSITIVE_KERNEL_SHA256,
        "selection_event_validity": "each_candidate_own_paths",
        "batch_expected_error_types": [error.__name__ for error in EXPECTED_BATCH_ERRORS],
        "acceleration": ["schedule_LRU", "per_replay_moment_cache", "per_replay_projection_cache", "bounded_compact_records", "optional_process_parallelism"],
        "calibration_maximum_batch_size_default": 256,
        "calibration_maximum_workers": 32,
    })
    base.pop("projection_tolerance", None)
    return base


def runtime_semantics_sha256() -> str:
    return _canonical_sha(runtime_semantics_manifest())


__all__ = [
    "BatchResult", "CalibrationBatchResult", "CalibrationRecord", "Configuration",
    "EligibleCalendarContract", "FAMILY_IDS", "FamilyResult", "FIXED_POLICIES",
    "INITIAL_HOLDINGS", "KernelV7Error", "ORDERED_SLEEVES", "PathResult",
    "ProjectionCertificate", "REQUIRED_NUMPY_VERSION", "ReplayWorkspace",
    "TournamentResult", "assert_dependencies", "authenticate_eligible_calendar",
    "benchmark_candidate_independent_cache_v7", "certainty_equivalent",
    "configuration_registry", "estimate_target", "execute_calibration_batch_v7",
    "execute_path", "execute_tournament_batch_v7", "execute_tournament_synthetic_v7",
    "generated_authenticated_schedules", "project_bounded_simplex", "project_target",
    "project_target_with_certificate", "runtime_semantics_manifest",
    "runtime_semantics_sha256", "validate_eligible_calendar", "verify_fold_v4_runtime",
]
