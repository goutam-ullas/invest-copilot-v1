"""Bounded results-blind strategic tournament v8 integrity successor."""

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
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from app.fund_policy import strategic_tournament_kernel_v7 as _v7


ORDERED_SLEEVES = _v7.ORDERED_SLEEVES
FAMILY_IDS = _v7.FAMILY_IDS
REQUIRED_NUMPY_VERSION = _v7.REQUIRED_NUMPY_VERSION
NO_VALID_CONFIGURATION = _v7.NO_VALID_CONFIGURATION
INITIAL_HOLDINGS = _v7.INITIAL_HOLDINGS
FAMILY_COMPLEXITY_RANK = _v7.FAMILY_COMPLEXITY_RANK
V7_TRANSITIVE_KERNEL_SHA256 = "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"
INTERNAL_SCHEDULER_SOURCE_SHA256 = "87942f7599cd5f4d8f5bb83021da53c1a69432490d2247e53147f2a178f41afd"
INTERNAL_SCHEDULER_CODE_SHA256 = "c2845827d6677427c7dac332baa0f929e0df210ceaad3035dd05d792b0b8891f"
EXPECTED_ERRORS = (ValueError, TypeError, OverflowError, FloatingPointError, np.linalg.LinAlgError)

EligibleCalendarContract = _v7.EligibleCalendarContract
Configuration = _v7.Configuration
PathResult = _v7.PathResult
FamilyResult = _v7.FamilyResult
TournamentResult = _v7.TournamentResult


class KernelV8Error(ValueError):
    """Fail-closed v8 integrity or execution error."""


@dataclass(frozen=True)
class ProjectionCertificateV8:
    iterations: int
    primal_violation: float
    iterate_residual: float
    correction_residual: float
    provenance: str
    original_certificate_sha256: str


@dataclass
class ProjectionWorkspaceV8:
    def __post_init__(self) -> None:
        self.cache: dict[tuple[bytes, bytes], tuple[np.ndarray, ProjectionCertificateV8]] = {}
        self.hits = 0
        self.misses = 0


@dataclass(frozen=True)
class BatchResultV8:
    results: tuple[TournamentResult | None, ...]
    failures: tuple[str | None, ...]


@dataclass(frozen=True)
class CompactReplayRecordV8:
    index: int
    valid: bool
    frozen_family_id: str | None
    final_configuration_id: str | None
    schedule_sha256: str | None
    complete_replay_sha256: str | None
    failure: str | None


@dataclass(frozen=True)
class CompactBatchResultV8:
    records: tuple[CompactReplayRecordV8, ...]
    elapsed_seconds: float
    workers: int
    backend: str


@dataclass(frozen=True)
class BenchmarkContractV8:
    schema_version: str
    repetitions: int
    workers: int
    backend: str
    elapsed_seconds: float
    seconds_per_replication: float | None
    completed_records: int
    failed_records: int
    equal_input_digests_equal: bool | None
    calibration_practicality_claim: bool
    extrapolation_authorized: bool


def assert_dependencies() -> None:
    try:
        _v7.assert_dependencies()
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(str(exc)) from exc


def authenticate_eligible_calendar(
    date_labels: Sequence[str], *, source_kind: str, source_artifact_sha256: str,
) -> EligibleCalendarContract:
    try:
        return _v7.authenticate_eligible_calendar(
            date_labels, source_kind=source_kind, source_artifact_sha256=source_artifact_sha256,
        )
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(str(exc)) from exc


def validate_eligible_calendar(contract: EligibleCalendarContract) -> EligibleCalendarContract:
    try:
        return _v7.validate_eligible_calendar(contract)
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(str(exc)) from exc


def configuration_registry() -> tuple[Configuration, ...]:
    return _v7.configuration_registry()


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _internal_strategic_schedules(n_returns: int) -> dict[str, Any]:
    """Generate both v7 schedules with no imported or module-helper dependency."""
    def integer(name: str, value: int, minimum: int) -> int:
        if type(value) is not int or value < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
        return value

    def interval(name: str, start: int, end: int, domain: int) -> list[int]:
        if not 0 <= start <= end <= domain:
            raise ValueError(f"{name} boundary outside [0,N]")
        return [start, end]

    def overlap(left: list[int], right: list[int]) -> bool:
        return max(left[0], right[0]) < min(left[1], right[1])

    def build(
        *, effective_lookback: int, inner_folds: int, inner_validation: int,
        outer_folds: int, outer_validation: int, outer_step: int,
        holdout_return_months: int, inner_label_overlap_purge: int,
        inner_publication_gap: int, inner_post_validation_embargo: int,
        outer_label_overlap_purge: int, outer_publication_gap: int,
        outer_post_validation_embargo: int, pre_holdout_seal: int,
    ) -> dict[str, Any]:
        domain = integer("n_returns", n_returns, 0)
        lookback = integer("effective_lookback", effective_lookback, 1)
        inner_count = integer("inner_folds", inner_folds, 1)
        inner_length = integer("inner_validation", inner_validation, 1)
        outer_count = integer("outer_folds", outer_folds, 1)
        outer_length = integer("outer_validation", outer_validation, 1)
        step = integer("outer_step", outer_step, 1)
        holdout = integer("holdout_return_months", holdout_return_months, 0)
        inner_purge = integer("inner_label_overlap_purge", inner_label_overlap_purge, 0)
        inner_gap = integer("inner_publication_gap", inner_publication_gap, 0)
        inner_embargo = integer("inner_post_validation_embargo", inner_post_validation_embargo, 0)
        outer_purge = integer("outer_label_overlap_purge", outer_label_overlap_purge, 0)
        outer_gap = integer("outer_publication_gap", outer_publication_gap, 0)
        outer_embargo = integer("outer_post_validation_embargo", outer_post_validation_embargo, 0)
        seal = integer("pre_holdout_seal", pre_holdout_seal, 0)
        if holdout > domain:
            raise ValueError("holdout boundary outside [0,N]")
        holdout_start = domain - holdout
        if seal > holdout_start:
            raise ValueError("pre-holdout seal boundary outside [0,N]")
        first = lookback + inner_purge + inner_gap + inner_count * inner_length + outer_purge + outer_gap
        numerator = domain - holdout - seal - first - outer_length
        available = 0 if numerator < 0 else 1 + numerator // step
        if outer_count > available:
            raise ValueError(f"authenticated eligible calendar supports {available} of {outer_count} required outer folds")
        folds: list[dict[str, Any]] = []
        for number in range(outer_count):
            outer_start = first + number * step
            gap_start = outer_start - outer_purge - outer_gap
            training_stop = gap_start
            for prior in folds:
                if prior["outer_validation_reusable_at_boundary"] > outer_start:
                    training_stop = min(training_stop, prior["outer_validation_return_interval"][0])
            inner_first = training_stop - inner_count * inner_length
            inner: list[dict[str, Any]] = []
            for index in range(inner_count):
                start = inner_first + index * inner_length
                nominal_stop = start - inner_purge - inner_gap
                estimate_stop = nominal_stop
                for prior in inner:
                    if prior["validation_reusable_at_boundary"] > start:
                        estimate_stop = min(estimate_stop, prior["validation_return_interval"][0])
                end = start + inner_length
                inner.append({
                    "fold": index + 1,
                    "estimation_return_interval": interval("inner estimation", 0, estimate_stop, domain),
                    "label_overlap_purge_interval": interval("inner purge", nominal_stop, start - inner_gap, domain),
                    "publication_gap_interval": interval("inner publication", start - inner_gap, start, domain),
                    "validation_return_interval": interval("inner validation", start, end, domain),
                    "post_validation_embargo_interval": interval("inner embargo", end, end + inner_embargo, domain),
                    "validation_reusable_at_boundary": end + inner_embargo,
                })
            outer_end = outer_start + outer_length
            folds.append({
                "fold": number + 1,
                "outer_training_return_interval": interval("outer training", 0, training_stop, domain),
                "inner_schedule_recomputed_for_this_outer_fold": inner,
                "outer_label_overlap_purge_interval": interval("outer purge", gap_start, outer_start - outer_gap, domain),
                "outer_publication_gap_interval": interval("outer publication", outer_start - outer_gap, outer_start, domain),
                "outer_validation_return_interval": interval("outer validation", outer_start, outer_end, domain),
                "outer_post_validation_embargo_interval": interval("outer embargo", outer_end, outer_end + outer_embargo, domain),
                "outer_validation_reusable_at_boundary": outer_end + outer_embargo,
            })
        freeze = holdout_start - seal
        result = {
            "return_cell_domain": [0, domain], "folds": folds,
            "pre_holdout_seal_interval": interval("pre-holdout seal", freeze, holdout_start, domain),
            "champion_freeze_boundary": freeze,
            "holdout_return_cell_interval": interval("holdout", holdout_start, domain, domain),
            "champion_freeze_precedes_any_holdout_return_cell": freeze <= holdout_start,
            "partial_blocks_used": False,
        }
        if any(fold["outer_validation_return_interval"][1] > freeze for fold in folds):
            raise ValueError("development overlaps sealed holdout")
        for fold_index, current in enumerate(folds):
            current_start = current["outer_validation_return_interval"][0]
            for prior in folds[:fold_index]:
                if prior["outer_validation_reusable_at_boundary"] > current_start and overlap(
                    current["outer_training_return_interval"], prior["outer_validation_return_interval"]
                ):
                    raise ValueError("strategic training overlaps prior nonreusable validation return cells")
            inner = current["inner_schedule_recomputed_for_this_outer_fold"]
            for inner_index, inner_current in enumerate(inner):
                inner_start = inner_current["validation_return_interval"][0]
                for inner_prior in inner[:inner_index]:
                    if inner_prior["validation_reusable_at_boundary"] > inner_start and overlap(
                        inner_current["estimation_return_interval"], inner_prior["validation_return_interval"]
                    ):
                        raise ValueError("strategic inner estimation overlaps prior nonreusable validation return cells")
        return result

    outer = build(
        effective_lookback=60, inner_folds=2, inner_validation=6,
        outer_folds=5, outer_validation=12, outer_step=12,
        holdout_return_months=36, inner_label_overlap_purge=1,
        inner_publication_gap=1, inner_post_validation_embargo=1,
        outer_label_overlap_purge=1, outer_publication_gap=1,
        outer_post_validation_embargo=1, pre_holdout_seal=0,
    )
    final = build(
        effective_lookback=n_returns - 64, inner_folds=2, inner_validation=6,
        outer_folds=2, outer_validation=6, outer_step=6,
        holdout_return_months=36, inner_label_overlap_purge=1,
        inner_publication_gap=1, inner_post_validation_embargo=1,
        outer_label_overlap_purge=1, outer_publication_gap=1,
        outer_post_validation_embargo=1, pre_holdout_seal=0,
    )
    return {"outer": outer, "final": final}


def verify_internal_scheduler_runtime() -> None:
    try:
        source = inspect.getsource(_internal_strategic_schedules).encode("utf-8")
        code = marshal.dumps(_internal_strategic_schedules.__code__)
    except (OSError, TypeError, ValueError, AttributeError) as exc:
        raise KernelV8Error("internal scheduler is not inspectable") from exc
    if hashlib.sha256(source).hexdigest() != INTERNAL_SCHEDULER_SOURCE_SHA256:
        raise KernelV8Error("internal scheduler source identity failed")
    if hashlib.sha256(code).hexdigest() != INTERNAL_SCHEDULER_CODE_SHA256:
        raise KernelV8Error("internal scheduler code identity failed")


@functools.lru_cache(maxsize=16)
def _cached_schedule_bytes(n_returns: int) -> tuple[bytes, bytes, str]:
    schedules = _internal_strategic_schedules(n_returns)
    outer = schedules["outer"]
    final = schedules["final"]
    outer_bytes = json.dumps(outer, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    final_bytes = json.dumps(final, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return outer_bytes, final_bytes, _canonical_sha(schedules)


def generated_authenticated_schedules(
    contract: EligibleCalendarContract, asserted_schedules: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    verify_internal_scheduler_runtime()
    authenticated = validate_eligible_calendar(contract)
    try:
        outer_bytes, final_bytes, schedule_sha = _cached_schedule_bytes(authenticated.n_returns)
    except EXPECTED_ERRORS as exc:
        if isinstance(exc, KernelV8Error):
            raise
        raise KernelV8Error(str(exc)) from exc
    outer = json.loads(outer_bytes)
    final = json.loads(final_bytes)
    if asserted_schedules is not None:
        if not isinstance(asserted_schedules, Mapping) or set(asserted_schedules) != {"outer", "final", "sha256"}:
            raise KernelV8Error("asserted schedules have invalid schema")
        if asserted_schedules["outer"] != outer or asserted_schedules["final"] != final or asserted_schedules["sha256"] != schedule_sha:
            raise KernelV8Error("caller-supplied schedule assertion differs from authenticated internal generation")
    return outer, final, schedule_sha


def _certificate_digest(certificate: _v7.ProjectionCertificate) -> str:
    return _canonical_sha({
        "iterations": certificate.iterations,
        "primal_violation": {"float_hex": float(certificate.primal_violation).hex()},
        "iterate_residual": {"float_hex": float(certificate.iterate_residual).hex()},
        "correction_residual": {"float_hex": float(certificate.correction_residual).hex()},
    })


def project_target_with_certificate(
    raw: Sequence[float], previous: Sequence[float], *, workspace: ProjectionWorkspaceV8 | None = None,
) -> tuple[np.ndarray, ProjectionCertificateV8]:
    try:
        raw_array = np.asarray(raw, dtype=np.float64)
        previous_array = np.asarray(previous, dtype=np.float64)
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(f"projection input conversion failed: {exc}") from exc
    key = (raw_array.tobytes(), previous_array.tobytes())
    if workspace is not None and key in workspace.cache:
        workspace.hits += 1
        weights, original = workspace.cache[key]
        return weights.copy(), ProjectionCertificateV8(
            original.iterations, original.primal_violation, original.iterate_residual,
            original.correction_residual, "cache_hit", original.original_certificate_sha256,
        )
    if workspace is not None:
        workspace.misses += 1
    try:
        weights, certificate = _v7.project_target_with_certificate(raw_array, previous_array, workspace=None)
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(str(exc)) from exc
    digest = _certificate_digest(certificate)
    result = ProjectionCertificateV8(
        certificate.iterations, certificate.primal_violation, certificate.iterate_residual,
        certificate.correction_residual, "computed", digest,
    )
    if workspace is not None:
        workspace.cache[key] = (weights.copy(), result)
    return weights, result


def project_target(
    raw: Sequence[float], previous: Sequence[float], *, workspace: ProjectionWorkspaceV8 | None = None,
) -> np.ndarray:
    return project_target_with_certificate(raw, previous, workspace=workspace)[0]


def _canonicalize(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return {"integer": str(int(value))}
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if math.isnan(number):
            encoded = "nan"
        elif math.isinf(number):
            encoded = "+inf" if number > 0 else "-inf"
        else:
            encoded = number.hex()
        return {"float": encoded}
    if isinstance(value, Mapping):
        return {str(key): _canonicalize(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_canonicalize(item) for item in value]
    raise KernelV8Error(f"unsupported canonical replay value: {type(value).__name__}")


def complete_replay_payload_v8(result: TournamentResult) -> dict[str, Any]:
    family_results = {
        family: {
            "family_id": item.family_id, "valid": item.valid, "score": item.score,
            "outer_selected_configurations": item.outer_selected_configurations,
            "outer_path_ids": item.outer_path_ids, "failure_reason": item.failure_reason,
        }
        for family, item in sorted(result.family_results.items())
    }
    paths = {
        path_id: {
            "path_id": path.path_id, "phase": path.phase, "fold": path.fold,
            "family_id": path.family_id, "configuration_id": path.configuration_id,
            "interval": path.interval, "net_returns": path.net_returns,
            "valid": path.valid, "failure_reason": path.failure_reason,
            "ledger": path.ledger,
        }
        for path_id, path in sorted(result.paths.items())
    }
    raw = {
        "digest_schema": "strategic-tournament-v8-complete-replay:v1",
        "result": {
            "valid": result.valid, "n_returns": result.n_returns,
            "schedule_sha256": result.schedule_sha256,
            "frozen_family_id": result.frozen_family_id,
            "final_configuration_id": result.final_configuration_id,
            "holdout_path_id": result.holdout_path_id,
            "failure_reason": result.failure_reason,
        },
        "family_results": family_results,
        "paths": paths,
        "master_ledger": result.ledger,
    }
    return _canonicalize(raw)


def complete_replay_digest_v8(result: TournamentResult) -> str:
    return _canonical_sha(complete_replay_payload_v8(result))


def _selection_event(**kwargs: Any) -> Mapping[str, Any]:
    return _v7._selection_event(**kwargs)


def _record_path(paths: dict[str, PathResult], ledger: list[Mapping[str, Any]], path: PathResult) -> None:
    return _v7._record_path(paths, ledger, path)


def execute_tournament_synthetic_v8(
    returns: np.ndarray, eligible_calendar: EligibleCalendarContract, *,
    asserted_schedules: Mapping[str, Any] | None = None, cache_enabled: bool = True,
) -> TournamentResult:
    assert_dependencies()
    contract = validate_eligible_calendar(eligible_calendar)
    try:
        matrix = np.asarray(returns, dtype=np.float64)
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(f"synthetic matrix conversion failed: {exc}") from exc
    if matrix.shape != (contract.n_returns, 6) or not np.isfinite(matrix).all():
        raise KernelV8Error("synthetic matrix must match authenticated N and contain six finite sleeves")
    outer, final, schedule_sha = generated_authenticated_schedules(contract, asserted_schedules)
    workspace = _v7.ReplayWorkspace(matrix, cache_enabled=cache_enabled)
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
                    path = _v7.execute_path(
                        matrix, configuration, inner["validation_return_interval"],
                        estimation_stop=inner["estimation_return_interval"][1],
                        phase="outer_inner_candidate", fold=f"{fold_id}.{inner['fold']}",
                        date_labels=contract.date_labels, workspace=workspace,
                    )
                    _record_path(paths, ledger, path)
                    candidate_paths.append(path)
                candidates[configuration.configuration_id] = candidate_paths
            chosen, _, _ = _v7._choose_configuration(candidates, registry)
            for configuration in by_family[family]:
                valid, score, failure = _v7._candidate_status(candidates[configuration.configuration_id])
                ledger.append(_selection_event(
                    phase="outer_inner_selection", fold=fold_id, family_id=family,
                    configuration_id=configuration.configuration_id,
                    selected=configuration.configuration_id == chosen,
                    score=score, valid=valid, failure_reason=failure,
                ))
            if chosen is None:
                family_outer_configs[family].append(NO_VALID_CONFIGURATION)
                continue
            outer_path = _v7.execute_path(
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
                score=_v7.certainty_equivalent(outer_path.net_returns) if outer_path.valid else None,
                valid=outer_path.valid, failure_reason=outer_path.failure_reason,
            ))
    family_results: dict[str, FamilyResult] = {}
    family_candidates: list[tuple[float, int, str]] = []
    for family in FAMILY_IDS:
        complete = len(family_outer_configs[family]) == 5 and len(family_outer_paths[family]) == 5
        reason = None if complete else "incomplete-five-fold-family-procedure"
        score = None
        if complete:
            score = float(np.median([_v7.certainty_equivalent(paths[path_id].net_returns) for path_id in family_outer_paths[family]]))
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
            path = _v7.execute_path(
                matrix, configuration, fold["outer_validation_return_interval"],
                estimation_stop=fold["outer_training_return_interval"][1],
                phase="final_candidate", fold=str(fold["fold"]),
                date_labels=contract.date_labels, workspace=workspace,
            )
            _record_path(paths, ledger, path)
            candidate_paths.append(path)
        final_candidates[configuration.configuration_id] = candidate_paths
    chosen, _, failure = _v7._choose_configuration(final_candidates, registry)
    for configuration in by_family[winner]:
        valid, score, candidate_failure = _v7._candidate_status(final_candidates[configuration.configuration_id])
        ledger.append(_selection_event(
            phase="final_configuration_freeze", fold="all-2", family_id=winner,
            configuration_id=configuration.configuration_id,
            selected=configuration.configuration_id == chosen,
            score=score, valid=valid, failure_reason=candidate_failure,
        ))
    if chosen is None:
        return TournamentResult(False, contract.n_returns, schedule_sha, MappingProxyType(family_results),
                                winner, None, None, MappingProxyType(paths), tuple(ledger),
                                failure or "winning-family-no-valid-final-configuration")
    holdout = _v7.execute_path(
        matrix, registry[chosen], outer["holdout_return_cell_interval"],
        estimation_stop=outer["champion_freeze_boundary"], phase="synthetic_holdout",
        fold="holdout", date_labels=contract.date_labels, workspace=workspace,
    )
    _record_path(paths, ledger, holdout)
    ledger.append(_selection_event(
        phase="synthetic_holdout_result", fold="holdout", family_id=winner,
        configuration_id=chosen, selected=holdout.valid,
        score=_v7.certainty_equivalent(holdout.net_returns) if holdout.valid else None,
        valid=holdout.valid, failure_reason=holdout.failure_reason,
    ))
    return TournamentResult(
        holdout.valid, contract.n_returns, schedule_sha, MappingProxyType(family_results),
        winner, chosen, holdout.path_id, MappingProxyType(paths), tuple(ledger),
        holdout.failure_reason,
    )


def _normalize_error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def execute_tournament_batch_v8(
    matrices: Iterable[np.ndarray], calendars: Iterable[EligibleCalendarContract], *,
    fail_fast: bool = False, cache_enabled: bool = True,
) -> BatchResultV8:
    try:
        matrix_items = tuple(matrices)
        calendar_items = tuple(calendars)
    except EXPECTED_ERRORS as exc:
        raise KernelV8Error(f"batch materialization failed: {exc}") from exc
    if len(matrix_items) != len(calendar_items):
        raise KernelV8Error("batch matrices and calendars must have identical lengths")
    results: list[TournamentResult | None] = []
    failures: list[str | None] = []
    for matrix, contract in zip(matrix_items, calendar_items, strict=True):
        try:
            results.append(execute_tournament_synthetic_v8(matrix, contract, cache_enabled=cache_enabled))
            failures.append(None)
        except EXPECTED_ERRORS as exc:
            if fail_fast:
                if isinstance(exc, KernelV8Error):
                    raise
                raise KernelV8Error(_normalize_error(exc)) from exc
            results.append(None)
            failures.append(_normalize_error(exc))
    return BatchResultV8(tuple(results), tuple(failures))


def _compact_worker(payload: tuple[int, np.ndarray, EligibleCalendarContract, bool]) -> CompactReplayRecordV8:
    index, matrix, contract, cache_enabled = payload
    try:
        result = execute_tournament_synthetic_v8(matrix, contract, cache_enabled=cache_enabled)
        return CompactReplayRecordV8(
            index, result.valid, result.frozen_family_id, result.final_configuration_id,
            result.schedule_sha256, complete_replay_digest_v8(result), result.failure_reason,
        )
    except EXPECTED_ERRORS as exc:
        return CompactReplayRecordV8(index, False, None, None, None, None, _normalize_error(exc))


def execute_compact_batch_v8(
    matrices: Sequence[np.ndarray], calendars: Sequence[EligibleCalendarContract], *,
    workers: int = 1, backend: str = "serial", cache_enabled: bool = True,
    maximum_batch_size: int = 256,
) -> CompactBatchResultV8:
    if isinstance(matrices, (str, bytes)) or isinstance(calendars, (str, bytes)):
        raise KernelV8Error("compact inputs must be sequences")
    if len(matrices) != len(calendars) or not 0 <= len(matrices) <= maximum_batch_size:
        raise KernelV8Error("compact batch length is mismatched or exceeds its resource bound")
    if type(workers) is not int or not 1 <= workers <= 32:
        raise KernelV8Error("compact worker count is invalid")
    if backend not in {"serial", "process"}:
        raise KernelV8Error("compact backend must be serial or process")
    payloads = tuple((index, matrix, contract, cache_enabled) for index, (matrix, contract) in enumerate(zip(matrices, calendars, strict=True)))
    started = time.perf_counter()
    if workers == 1 or backend == "serial" or len(payloads) < 2:
        records = tuple(_compact_worker(payload) for payload in payloads)
        used_workers, used_backend = 1, "serial"
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as executor:
            records = tuple(executor.map(_compact_worker, payloads, chunksize=1))
        used_workers, used_backend = workers, "process"
    return CompactBatchResultV8(records, time.perf_counter() - started, used_workers, used_backend)


def benchmark_runtime_v8(
    matrices: Sequence[np.ndarray], calendars: Sequence[EligibleCalendarContract], *,
    workers: int = 1, backend: str = "serial", maximum_batch_size: int = 8,
) -> BenchmarkContractV8:
    """Report bounded observed runtime; never infer calibration practicality."""
    batch = execute_compact_batch_v8(
        matrices, calendars, workers=workers, backend=backend,
        maximum_batch_size=maximum_batch_size,
    )
    completed = sum(record.complete_replay_sha256 is not None for record in batch.records)
    failures = len(batch.records) - completed
    digests = [record.complete_replay_sha256 for record in batch.records if record.complete_replay_sha256]
    equal = None if len(digests) < 2 else len(set(digests)) == 1
    return BenchmarkContractV8(
        "strategic-tournament-v8-benchmark:v1", len(batch.records), batch.workers,
        batch.backend, batch.elapsed_seconds,
        None if not batch.records else batch.elapsed_seconds / len(batch.records),
        completed, failures, equal, False, False,
    )


def runtime_semantics_manifest() -> dict[str, Any]:
    return {
        "manifest_version": "strategic-tournament-v8-runtime:v1",
        "v7_transitive_kernel_sha256": V7_TRANSITIVE_KERNEL_SHA256,
        "ordered_sleeves": list(ORDERED_SLEEVES),
        "family_ids": list(FAMILY_IDS),
        "configuration_ids": [item.configuration_id for item in configuration_registry()],
        "internal_scheduler_source_sha256": INTERNAL_SCHEDULER_SOURCE_SHA256,
        "internal_scheduler_code_sha256": INTERNAL_SCHEDULER_CODE_SHA256,
        "schedule_dependency_model": "single_self_contained_callable_with_local_helpers_and_literals",
        "complete_digest_schema": "strategic-tournament-v8-complete-replay:v1",
        "complete_digest_sections": ["result", "family_results", "paths", "master_ledger"],
        "float_encoding": "IEEE_754_hex_with_explicit_nan_positive_inf_negative_inf",
        "projection_certificate_fields": [
            "iterations", "primal_violation", "iterate_residual",
            "correction_residual", "provenance", "original_certificate_sha256",
        ],
        "projection_cache_provenance": ["computed", "cache_hit"],
        "benchmark_schema": "strategic-tournament-v8-benchmark:v1",
        "benchmark_calibration_practicality_claim": False,
        "benchmark_extrapolation_authorized": False,
        "current_N": 148, "required_N": 172, "additional_months_required": 24,
        "operational_authority": False,
    }


def runtime_semantics_sha256() -> str:
    return _canonical_sha(runtime_semantics_manifest())


__all__ = [
    "BatchResultV8", "BenchmarkContractV8", "CompactBatchResultV8",
    "CompactReplayRecordV8", "EligibleCalendarContract", "FAMILY_IDS",
    "INITIAL_HOLDINGS", "KernelV8Error", "ProjectionCertificateV8",
    "ProjectionWorkspaceV8", "authenticate_eligible_calendar", "benchmark_runtime_v8",
    "complete_replay_digest_v8", "complete_replay_payload_v8", "configuration_registry",
    "execute_compact_batch_v8", "execute_tournament_batch_v8",
    "execute_tournament_synthetic_v8", "generated_authenticated_schedules",
    "project_target", "project_target_with_certificate", "runtime_semantics_manifest",
    "runtime_semantics_sha256", "validate_eligible_calendar",
    "verify_internal_scheduler_runtime",
]
