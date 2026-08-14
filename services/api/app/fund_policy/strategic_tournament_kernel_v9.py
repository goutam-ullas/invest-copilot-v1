"""Bounded results-blind strategic tournament v9 integrity successor."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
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
SCHEDULE_REGISTRY_SECTION_SHA256 = "b6f9677463b5dc20450c5637638ceb6275b364c7968c7e0fd71452e79ca2510c"
SCHEDULE_ARTIFACT_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v9-2026-08-08.json")
EXPECTED_ERRORS = (ValueError, TypeError, OverflowError, FloatingPointError, np.linalg.LinAlgError)

EligibleCalendarContract = _v7.EligibleCalendarContract
Configuration = _v7.Configuration
PathResult = _v7.PathResult
FamilyResult = _v7.FamilyResult
TournamentResult = _v7.TournamentResult


class KernelV9Error(ValueError):
    """Fail-closed v9 integrity or execution error."""


@dataclass(frozen=True)
class ProjectionCertificateV9:
    iterations: int
    primal_violation: float
    iterate_residual: float
    correction_residual: float
    provenance: str
    original_certificate_sha256: str


@dataclass
class ProjectionWorkspaceV9:
    def __post_init__(self) -> None:
        self.cache: dict[tuple[bytes, bytes], tuple[np.ndarray, ProjectionCertificateV9]] = {}
        self.hits = 0
        self.misses = 0


@dataclass(frozen=True)
class BatchResultV9:
    results: tuple[TournamentResult | None, ...]
    failures: tuple[str | None, ...]


@dataclass(frozen=True)
class CompactReplayRecordV9:
    index: int
    valid: bool
    frozen_family_id: str | None
    final_configuration_id: str | None
    schedule_sha256: str | None
    complete_replay_sha256: str | None
    failure: str | None


@dataclass(frozen=True)
class CompactBatchResultV9:
    records: tuple[CompactReplayRecordV9, ...]
    elapsed_seconds: float
    workers: int
    backend: str


@dataclass(frozen=True)
class BenchmarkContractV9:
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
        raise KernelV9Error(str(exc)) from exc


def authenticate_eligible_calendar(
    date_labels: Sequence[str], *, source_kind: str, source_artifact_sha256: str,
) -> EligibleCalendarContract:
    try:
        return _v7.authenticate_eligible_calendar(
            date_labels, source_kind=source_kind, source_artifact_sha256=source_artifact_sha256,
        )
    except EXPECTED_ERRORS as exc:
        raise KernelV9Error(str(exc)) from exc


def validate_eligible_calendar(contract: EligibleCalendarContract) -> EligibleCalendarContract:
    try:
        return _v7.validate_eligible_calendar(contract)
    except EXPECTED_ERRORS as exc:
        raise KernelV9Error(str(exc)) from exc


def configuration_registry() -> tuple[Configuration, ...]:
    return _v7.configuration_registry()


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _load_schedule_registry() -> Mapping[str, Any]:
    """Load authenticated schedule bytes as data; never calculate fold boundaries."""
    path = (_repository_root() / SCHEDULE_ARTIFACT_PATH).resolve()
    root = _repository_root().resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.is_symlink():
        raise KernelV9Error("canonical schedule artifact is missing or unsafe")
    try:
        document = json.loads(path.read_text(encoding="ascii"))
        registry = document["canonical_schedule_registry"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise KernelV9Error("canonical schedule artifact cannot be parsed") from exc
    if _canonical_sha(registry) != SCHEDULE_REGISTRY_SECTION_SHA256:
        raise KernelV9Error("canonical schedule registry bytes differ from the reviewed artifact")
    if not isinstance(registry, Mapping) or set(registry) != {
        "schema", "generation_status", "arbitrary_caller_schedule_permitted",
        "future_N_policy", "entries",
    }:
        raise KernelV9Error("canonical schedule registry schema differs")
    if registry["schema"] != "strategic-tournament-v9-canonical-schedule-registry:v1":
        raise KernelV9Error("canonical schedule registry version differs")
    if registry["arbitrary_caller_schedule_permitted"] is not False:
        raise KernelV9Error("arbitrary caller schedules are forbidden")
    entries = registry["entries"]
    if not isinstance(entries, list) or len(entries) != 1:
        raise KernelV9Error("exactly one reviewed schedule entry is admissible")
    return registry


def authenticated_schedule_data(
    contract: EligibleCalendarContract,
) -> tuple[Mapping[str, Any], Mapping[str, Any], str]:
    authenticated = validate_eligible_calendar(contract)
    if authenticated.n_returns == 148:
        raise KernelV9Error("N=148 has 3 of 5 required outer folds; no reviewed canonical schedule artifact")
    registry = _load_schedule_registry()
    entries = registry["entries"]
    matches = [entry for entry in entries if type(entry.get("n_returns")) is int and entry["n_returns"] == authenticated.n_returns]
    if len(matches) != 1:
        raise KernelV9Error("no separately generated and reviewed canonical schedule artifact for authenticated N")
    entry = matches[0]
    if set(entry) != {"n_returns", "fold_design", "fold_contract_version", "schedule_sha256", "schedule"}:
        raise KernelV9Error("canonical schedule entry schema differs")
    if entry["fold_contract_version"] != "v4" or entry["n_returns"] != 172:
        raise KernelV9Error("canonical schedule entry is not an admitted fold-v4 design")
    schedule = entry["schedule"]
    schedule_sha = _canonical_sha(schedule)
    if schedule_sha != entry["schedule_sha256"] or schedule_sha != "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb":
        raise KernelV9Error("canonical schedule payload hash differs")
    if not isinstance(schedule, Mapping) or set(schedule) != {"outer", "final"}:
        raise KernelV9Error("canonical schedule payload schema differs")
    outer = schedule["outer"]
    final = schedule["final"]
    if len(outer.get("folds", ())) != 5 or len(final.get("folds", ())) != 2:
        raise KernelV9Error("canonical schedule fold inventory differs")
    if outer.get("return_cell_domain") != [0, 172] or final.get("return_cell_domain") != [0, 172]:
        raise KernelV9Error("canonical schedule return domain differs")
    if outer.get("holdout_return_cell_interval") != [136, 172] or final.get("holdout_return_cell_interval") != [136, 172]:
        raise KernelV9Error("canonical schedule holdout differs")
    return MappingProxyType(dict(outer)), MappingProxyType(dict(final)), schedule_sha


def _certificate_digest(certificate: _v7.ProjectionCertificate) -> str:
    return _canonical_sha({
        "iterations": certificate.iterations,
        "primal_violation": {"float_hex": float(certificate.primal_violation).hex()},
        "iterate_residual": {"float_hex": float(certificate.iterate_residual).hex()},
        "correction_residual": {"float_hex": float(certificate.correction_residual).hex()},
    })


def project_target_with_certificate(
    raw: Sequence[float], previous: Sequence[float], *, workspace: ProjectionWorkspaceV9 | None = None,
) -> tuple[np.ndarray, ProjectionCertificateV9]:
    try:
        raw_array = np.asarray(raw, dtype=np.float64)
        previous_array = np.asarray(previous, dtype=np.float64)
    except EXPECTED_ERRORS as exc:
        raise KernelV9Error(f"projection input conversion failed: {exc}") from exc
    key = (raw_array.tobytes(), previous_array.tobytes())
    if workspace is not None and key in workspace.cache:
        workspace.hits += 1
        weights, original = workspace.cache[key]
        return weights.copy(), ProjectionCertificateV9(
            original.iterations, original.primal_violation, original.iterate_residual,
            original.correction_residual, "cache_hit", original.original_certificate_sha256,
        )
    if workspace is not None:
        workspace.misses += 1
    try:
        weights, certificate = _v7.project_target_with_certificate(raw_array, previous_array, workspace=None)
    except EXPECTED_ERRORS as exc:
        raise KernelV9Error(str(exc)) from exc
    digest = _certificate_digest(certificate)
    result = ProjectionCertificateV9(
        certificate.iterations, certificate.primal_violation, certificate.iterate_residual,
        certificate.correction_residual, "computed", digest,
    )
    if workspace is not None:
        workspace.cache[key] = (weights.copy(), result)
    return weights, result


def project_target(
    raw: Sequence[float], previous: Sequence[float], *, workspace: ProjectionWorkspaceV9 | None = None,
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
    raise KernelV9Error(f"unsupported canonical replay value: {type(value).__name__}")


def complete_replay_payload_v9(result: TournamentResult) -> dict[str, Any]:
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
        "digest_schema": "strategic-tournament-v9-complete-replay:v1",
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


def complete_replay_digest_v9(result: TournamentResult) -> str:
    return _canonical_sha(complete_replay_payload_v9(result))


def _selection_event(**kwargs: Any) -> Mapping[str, Any]:
    return _v7._selection_event(**kwargs)


def _record_path(paths: dict[str, PathResult], ledger: list[Mapping[str, Any]], path: PathResult) -> None:
    return _v7._record_path(paths, ledger, path)


def execute_tournament_synthetic_v9(
    returns: np.ndarray, eligible_calendar: EligibleCalendarContract, *,
    cache_enabled: bool = True,
) -> TournamentResult:
    assert_dependencies()
    contract = validate_eligible_calendar(eligible_calendar)
    try:
        matrix = np.asarray(returns, dtype=np.float64)
    except EXPECTED_ERRORS as exc:
        raise KernelV9Error(f"synthetic matrix conversion failed: {exc}") from exc
    if matrix.shape != (contract.n_returns, 6) or not np.isfinite(matrix).all():
        raise KernelV9Error("synthetic matrix must match authenticated N and contain six finite sleeves")
    outer, final, schedule_sha = authenticated_schedule_data(contract)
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


def execute_tournament_batch_v9(
    matrices: Iterable[np.ndarray], calendars: Iterable[EligibleCalendarContract], *,
    fail_fast: bool = False, cache_enabled: bool = True,
) -> BatchResultV9:
    try:
        matrix_items = tuple(matrices)
        calendar_items = tuple(calendars)
    except EXPECTED_ERRORS as exc:
        raise KernelV9Error(f"batch materialization failed: {exc}") from exc
    if len(matrix_items) != len(calendar_items):
        raise KernelV9Error("batch matrices and calendars must have identical lengths")
    results: list[TournamentResult | None] = []
    failures: list[str | None] = []
    for matrix, contract in zip(matrix_items, calendar_items, strict=True):
        try:
            results.append(execute_tournament_synthetic_v9(matrix, contract, cache_enabled=cache_enabled))
            failures.append(None)
        except EXPECTED_ERRORS as exc:
            if fail_fast:
                if isinstance(exc, KernelV9Error):
                    raise
                raise KernelV9Error(_normalize_error(exc)) from exc
            results.append(None)
            failures.append(_normalize_error(exc))
    return BatchResultV9(tuple(results), tuple(failures))


def _compact_worker(payload: tuple[int, np.ndarray, EligibleCalendarContract, bool]) -> CompactReplayRecordV9:
    index, matrix, contract, cache_enabled = payload
    try:
        result = execute_tournament_synthetic_v9(matrix, contract, cache_enabled=cache_enabled)
        return CompactReplayRecordV9(
            index, result.valid, result.frozen_family_id, result.final_configuration_id,
            result.schedule_sha256, complete_replay_digest_v9(result), result.failure_reason,
        )
    except EXPECTED_ERRORS as exc:
        return CompactReplayRecordV9(index, False, None, None, None, None, _normalize_error(exc))


def execute_compact_batch_v9(
    matrices: Sequence[np.ndarray], calendars: Sequence[EligibleCalendarContract], *,
    workers: int = 1, backend: str = "serial", cache_enabled: bool = True,
    maximum_batch_size: int = 256,
) -> CompactBatchResultV9:
    if isinstance(matrices, (str, bytes)) or isinstance(calendars, (str, bytes)):
        raise KernelV9Error("compact inputs must be sequences")
    if len(matrices) != len(calendars) or not 0 <= len(matrices) <= maximum_batch_size:
        raise KernelV9Error("compact batch length is mismatched or exceeds its resource bound")
    if type(workers) is not int or not 1 <= workers <= 32:
        raise KernelV9Error("compact worker count is invalid")
    if backend not in {"serial", "process"}:
        raise KernelV9Error("compact backend must be serial or process")
    payloads = tuple((index, matrix, contract, cache_enabled) for index, (matrix, contract) in enumerate(zip(matrices, calendars, strict=True)))
    started = time.perf_counter()
    if workers == 1 or backend == "serial" or len(payloads) < 2:
        records = tuple(_compact_worker(payload) for payload in payloads)
        used_workers, used_backend = 1, "serial"
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as executor:
            records = tuple(executor.map(_compact_worker, payloads, chunksize=1))
        used_workers, used_backend = workers, "process"
    return CompactBatchResultV9(records, time.perf_counter() - started, used_workers, used_backend)


def benchmark_runtime_v9(
    matrices: Sequence[np.ndarray], calendars: Sequence[EligibleCalendarContract], *,
    workers: int = 1, backend: str = "serial", maximum_batch_size: int = 8,
) -> BenchmarkContractV9:
    """Report bounded observed runtime; never infer calibration practicality."""
    batch = execute_compact_batch_v9(
        matrices, calendars, workers=workers, backend=backend,
        maximum_batch_size=maximum_batch_size,
    )
    completed = sum(record.complete_replay_sha256 is not None for record in batch.records)
    failures = len(batch.records) - completed
    digests = [record.complete_replay_sha256 for record in batch.records if record.complete_replay_sha256]
    equal = None if len(digests) < 2 else len(set(digests)) == 1
    return BenchmarkContractV9(
        "strategic-tournament-v9-benchmark:v1", len(batch.records), batch.workers,
        batch.backend, batch.elapsed_seconds,
        None if not batch.records else batch.elapsed_seconds / len(batch.records),
        completed, failures, equal, False, False,
    )


def runtime_semantics_manifest() -> dict[str, Any]:
    return {
        "manifest_version": "strategic-tournament-v9-runtime:v1",
        "v7_transitive_kernel_sha256": V7_TRANSITIVE_KERNEL_SHA256,
        "ordered_sleeves": list(ORDERED_SLEEVES),
        "family_ids": list(FAMILY_IDS),
        "configuration_ids": [item.configuration_id for item in configuration_registry()],
        "schedule_registry_section_sha256": SCHEDULE_REGISTRY_SECTION_SHA256,
        "schedule_dependency_model": "authenticated_canonical_JSON_data_only_no_runtime_schedule_generation",
        "admissible_schedule_N": [172],
        "arbitrary_caller_schedule_permitted": False,
        "complete_digest_schema": "strategic-tournament-v9-complete-replay:v1",
        "complete_digest_sections": ["result", "family_results", "paths", "master_ledger"],
        "float_encoding": "IEEE_754_hex_with_explicit_nan_positive_inf_negative_inf",
        "projection_certificate_fields": [
            "iterations", "primal_violation", "iterate_residual",
            "correction_residual", "provenance", "original_certificate_sha256",
        ],
        "projection_cache_provenance": ["computed", "cache_hit"],
        "benchmark_schema": "strategic-tournament-v9-benchmark:v1",
        "benchmark_calibration_practicality_claim": False,
        "benchmark_extrapolation_authorized": False,
        "current_N": 148, "required_N": 172, "additional_months_required": 24,
        "operational_authority": False,
    }


def runtime_semantics_sha256() -> str:
    return _canonical_sha(runtime_semantics_manifest())


__all__ = [
    "BatchResultV9", "BenchmarkContractV9", "CompactBatchResultV9",
    "CompactReplayRecordV9", "EligibleCalendarContract", "FAMILY_IDS",
    "INITIAL_HOLDINGS", "KernelV9Error", "ProjectionCertificateV9",
    "ProjectionWorkspaceV9", "authenticate_eligible_calendar", "benchmark_runtime_v9",
    "complete_replay_digest_v9", "complete_replay_payload_v9", "configuration_registry",
    "execute_compact_batch_v9", "execute_tournament_batch_v9",
    "execute_tournament_synthetic_v9", "authenticated_schedule_data",
    "project_target", "project_target_with_certificate", "runtime_semantics_manifest",
    "runtime_semantics_sha256", "validate_eligible_calendar",
]
