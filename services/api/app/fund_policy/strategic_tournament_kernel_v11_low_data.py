"""Results-blind N=148 low-data research executor built on accepted v10 numerics."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

import numpy as np

from app.fund_policy import strategic_tournament_kernel_v7 as _v7
from app.fund_policy import strategic_tournament_kernel_v10 as _v10


ORDERED_SLEEVES = _v10.ORDERED_SLEEVES
FAMILY_IDS = _v10.FAMILY_IDS
INITIAL_HOLDINGS = _v10.INITIAL_HOLDINGS
FAMILY_COMPLEXITY_RANK = _v10.FAMILY_COMPLEXITY_RANK
NO_VALID_CONFIGURATION = _v10.NO_VALID_CONFIGURATION
EXPECTED_ERRORS = _v10.EXPECTED_ERRORS
EligibleCalendarContract = _v10.EligibleCalendarContract
Configuration = _v10.Configuration
PathResult = _v10.PathResult
FamilyResult = _v10.FamilyResult
TournamentResult = _v10.TournamentResult
ProjectionCertificateV10 = _v10.ProjectionCertificateV10
ProjectionWorkspaceV10 = _v10.ProjectionWorkspaceV10

SCHEDULE_ARTIFACT_PATH = Path(
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-2026-08-08.json"
)
EXPECTED_SCHEDULE_SHA256 = "c02faeb17724ca6cf333a2a5beb2ab7f0137cc85286e1a500c4ead397e9908da"


class KernelV11LowDataError(ValueError):
    """Fail-closed error for the separately preregistered N=148 executor."""


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[4]


def assert_dependencies() -> None:
    try:
        _v10.assert_dependencies()
    except EXPECTED_ERRORS as exc:
        raise KernelV11LowDataError(str(exc)) from exc


def authenticate_eligible_calendar(
    date_labels, *, source_kind: str, source_artifact_sha256: str,
) -> EligibleCalendarContract:
    try:
        return _v10.authenticate_eligible_calendar(
            date_labels,
            source_kind=source_kind,
            source_artifact_sha256=source_artifact_sha256,
        )
    except EXPECTED_ERRORS as exc:
        raise KernelV11LowDataError(str(exc)) from exc


def validate_eligible_calendar(contract: EligibleCalendarContract) -> EligibleCalendarContract:
    try:
        return _v10.validate_eligible_calendar(contract)
    except EXPECTED_ERRORS as exc:
        raise KernelV11LowDataError(str(exc)) from exc


def configuration_registry() -> tuple[Configuration, ...]:
    return _v10.configuration_registry()


def project_target_with_certificate(*args, **kwargs):
    return _v10.project_target_with_certificate(*args, **kwargs)


def project_target(*args, **kwargs):
    return _v10.project_target(*args, **kwargs)


def complete_replay_payload_v11_low_data(result: TournamentResult) -> dict[str, Any]:
    return _v10.complete_replay_payload_v10(result)


def complete_replay_digest_v11_low_data(result: TournamentResult) -> str:
    return _v10.complete_replay_digest_v10(result)


def authenticated_schedule_data(
    contract: EligibleCalendarContract,
) -> tuple[Mapping[str, Any], Mapping[str, Any], str]:
    authenticated = validate_eligible_calendar(contract)
    if authenticated.n_returns != 148:
        raise KernelV11LowDataError("v11 low-data admits exactly N=148")
    from app.fund_policy.strategic_tournament_v11_low_data import (
        validate_schedule_artifact_for_execution,
    )

    document = validate_schedule_artifact_for_execution(repo_root=_repository_root())
    entry = document["canonical_schedule_registry"]["entries"][0]
    schedule = entry["schedule"]
    digest = _canonical_sha(schedule)
    if digest != EXPECTED_SCHEDULE_SHA256 or digest != entry["schedule_sha256"]:
        raise KernelV11LowDataError("authenticated N=148 schedule hash differs")
    outer, final = schedule["outer"], schedule["final"]
    if len(outer["folds"]) != 3 or len(final["folds"]) != 2:
        raise KernelV11LowDataError("low-data fold inventory differs")
    if outer["return_cell_domain"] != [0, 148] or final["return_cell_domain"] != [0, 148]:
        raise KernelV11LowDataError("low-data return domain differs")
    if outer["holdout_return_cell_interval"] != [112, 148]:
        raise KernelV11LowDataError("low-data holdout differs")
    return MappingProxyType(dict(outer)), MappingProxyType(dict(final)), digest


def _selection_event(**kwargs: Any) -> Mapping[str, Any]:
    return _v7._selection_event(**kwargs)


def _record_path(
    paths: dict[str, PathResult], ledger: list[Mapping[str, Any]], path: PathResult,
) -> None:
    _v7._record_path(paths, ledger, path)


def execute_tournament_synthetic_v11_low_data(
    returns: np.ndarray,
    eligible_calendar: EligibleCalendarContract,
    *,
    cache_enabled: bool = True,
) -> TournamentResult:
    """Run only the synthetic three-fold research procedure; grants no empirical authority."""
    assert_dependencies()
    contract = validate_eligible_calendar(eligible_calendar)
    try:
        matrix = np.asarray(returns, dtype=np.float64)
    except EXPECTED_ERRORS as exc:
        raise KernelV11LowDataError(f"synthetic matrix conversion failed: {exc}") from exc
    if matrix.shape != (148, 6) or contract.n_returns != 148 or not np.isfinite(matrix).all():
        raise KernelV11LowDataError("synthetic matrix and authenticated calendar must be finite N=148 by 6")
    outer, final, schedule_sha = authenticated_schedule_data(contract)
    workspace = _v7.ReplayWorkspace(matrix, cache_enabled=cache_enabled)
    configurations = configuration_registry()
    registry = {item.configuration_id: item for item in configurations}
    by_family = {
        family: tuple(item for item in configurations if item.family_id == family)
        for family in FAMILY_IDS
    }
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
                        matrix,
                        configuration,
                        inner["validation_return_interval"],
                        estimation_stop=inner["estimation_return_interval"][1],
                        phase="outer_inner_candidate",
                        fold=f"{fold_id}.{inner['fold']}",
                        date_labels=contract.date_labels,
                        workspace=workspace,
                    )
                    _record_path(paths, ledger, path)
                    candidate_paths.append(path)
                candidates[configuration.configuration_id] = candidate_paths
            chosen, _, _ = _v7._choose_configuration(candidates, registry)
            for configuration in by_family[family]:
                valid, score, failure = _v7._candidate_status(
                    candidates[configuration.configuration_id]
                )
                ledger.append(_selection_event(
                    phase="outer_inner_selection",
                    fold=fold_id,
                    family_id=family,
                    configuration_id=configuration.configuration_id,
                    selected=configuration.configuration_id == chosen,
                    score=score,
                    valid=valid,
                    failure_reason=failure,
                ))
            if chosen is None:
                family_outer_configs[family].append(NO_VALID_CONFIGURATION)
                continue
            outer_path = _v7.execute_path(
                matrix,
                registry[chosen],
                outer_fold["outer_validation_return_interval"],
                estimation_stop=outer_fold["outer_training_return_interval"][1],
                phase="outer_validation",
                fold=fold_id,
                date_labels=contract.date_labels,
                workspace=workspace,
            )
            _record_path(paths, ledger, outer_path)
            if outer_path.valid:
                family_outer_configs[family].append(chosen)
                family_outer_paths[family].append(outer_path.path_id)
            else:
                family_outer_configs[family].append(NO_VALID_CONFIGURATION)
            ledger.append(_selection_event(
                phase="outer_fold_result",
                fold=fold_id,
                family_id=family,
                configuration_id=chosen,
                selected=outer_path.valid,
                score=_v7.certainty_equivalent(outer_path.net_returns) if outer_path.valid else None,
                valid=outer_path.valid,
                failure_reason=outer_path.failure_reason,
            ))

    family_results: dict[str, FamilyResult] = {}
    family_candidates: list[tuple[float, int, str]] = []
    for family in FAMILY_IDS:
        complete = (
            len(family_outer_configs[family]) == 3
            and len(family_outer_paths[family]) == 3
        )
        reason = None if complete else "incomplete-three-fold-low-data-family-procedure"
        score = None
        if complete:
            score = float(np.median([
                _v7.certainty_equivalent(paths[path_id].net_returns)
                for path_id in family_outer_paths[family]
            ]))
            family_candidates.append((-score, FAMILY_COMPLEXITY_RANK[family], family))
        family_results[family] = FamilyResult(
            family,
            complete,
            score,
            tuple(family_outer_configs[family]),
            tuple(family_outer_paths[family]),
            reason,
        )
        ledger.append(_selection_event(
            phase="family_scoring_low_data_research_only",
            fold="all-3",
            family_id=family,
            configuration_id=None,
            selected=False,
            score=score,
            valid=complete,
            failure_reason=reason,
        ))
    if not family_candidates:
        ledger.append(_selection_event(
            phase="family_freeze_low_data_research_only",
            fold="all-3",
            family_id=None,
            configuration_id=None,
            selected=False,
            score=None,
            valid=False,
            failure_reason="no-valid-family",
        ))
        return TournamentResult(
            False,
            148,
            schedule_sha,
            MappingProxyType(family_results),
            None,
            None,
            None,
            MappingProxyType(paths),
            tuple(ledger),
            "no-valid-family",
        )

    _, _, winner = min(family_candidates)
    for family in FAMILY_IDS:
        ledger.append(_selection_event(
            phase="family_freeze_low_data_research_only",
            fold="all-3",
            family_id=family,
            configuration_id=None,
            selected=family == winner,
            score=family_results[family].score,
            valid=family_results[family].valid,
            failure_reason=family_results[family].failure_reason,
        ))

    final_candidates: dict[str, list[PathResult]] = {}
    for configuration in by_family[winner]:
        candidate_paths = []
        for fold in final["folds"]:
            path = _v7.execute_path(
                matrix,
                configuration,
                fold["outer_validation_return_interval"],
                estimation_stop=fold["outer_training_return_interval"][1],
                phase="final_candidate_low_data_research_only",
                fold=str(fold["fold"]),
                date_labels=contract.date_labels,
                workspace=workspace,
            )
            _record_path(paths, ledger, path)
            candidate_paths.append(path)
        final_candidates[configuration.configuration_id] = candidate_paths
    chosen, _, failure = _v7._choose_configuration(final_candidates, registry)
    for configuration in by_family[winner]:
        valid, score, candidate_failure = _v7._candidate_status(
            final_candidates[configuration.configuration_id]
        )
        ledger.append(_selection_event(
            phase="final_configuration_freeze_low_data_research_only",
            fold="all-2",
            family_id=winner,
            configuration_id=configuration.configuration_id,
            selected=configuration.configuration_id == chosen,
            score=score,
            valid=valid,
            failure_reason=candidate_failure,
        ))
    if chosen is None:
        return TournamentResult(
            False,
            148,
            schedule_sha,
            MappingProxyType(family_results),
            winner,
            None,
            None,
            MappingProxyType(paths),
            tuple(ledger),
            failure or "winning-family-no-valid-final-configuration",
        )

    holdout = _v7.execute_path(
        matrix,
        registry[chosen],
        outer["holdout_return_cell_interval"],
        estimation_stop=outer["champion_freeze_boundary"],
        phase="synthetic_holdout_low_data_research_only",
        fold="holdout",
        date_labels=contract.date_labels,
        workspace=workspace,
    )
    _record_path(paths, ledger, holdout)
    ledger.append(_selection_event(
        phase="synthetic_holdout_result_low_data_research_only",
        fold="holdout",
        family_id=winner,
        configuration_id=chosen,
        selected=holdout.valid,
        score=_v7.certainty_equivalent(holdout.net_returns) if holdout.valid else None,
        valid=holdout.valid,
        failure_reason=holdout.failure_reason,
    ))
    return TournamentResult(
        holdout.valid,
        148,
        schedule_sha,
        MappingProxyType(family_results),
        winner,
        chosen,
        holdout.path_id,
        MappingProxyType(paths),
        tuple(ledger),
        holdout.failure_reason,
    )


def runtime_semantics_manifest() -> dict[str, Any]:
    return {
        "manifest_version": "strategic-tournament-v11-low-data-runtime:v1",
        "accepted_v10_numerical_executor_sha256": hashlib.sha256(
            Path(_v10.__file__).read_bytes()
        ).hexdigest(),
        "ordered_sleeves": list(ORDERED_SLEEVES),
        "family_ids": list(FAMILY_IDS),
        "configuration_ids": [item.configuration_id for item in configuration_registry()],
        "admissible_schedule_N": [148],
        "outer_fold_count": 3,
        "schedule_sha256": EXPECTED_SCHEDULE_SHA256,
        "arbitrary_caller_schedule_permitted": False,
        "complete_digest_schema": "strategic-tournament-v9-complete-replay:v1",
        "claim_family": "three_fold_low_data_synthetic_selection_stability_only",
        "five_fold_equivalence_claimed": False,
        "inference_calibration_admission_or_operational_authority": False,
    }


def runtime_semantics_sha256() -> str:
    return _canonical_sha(runtime_semantics_manifest())


__all__ = [
    "EligibleCalendarContract",
    "FAMILY_IDS",
    "INITIAL_HOLDINGS",
    "KernelV11LowDataError",
    "ProjectionCertificateV10",
    "ProjectionWorkspaceV10",
    "authenticated_schedule_data",
    "authenticate_eligible_calendar",
    "complete_replay_digest_v11_low_data",
    "complete_replay_payload_v11_low_data",
    "configuration_registry",
    "execute_tournament_synthetic_v11_low_data",
    "project_target",
    "project_target_with_certificate",
    "runtime_semantics_manifest",
    "runtime_semantics_sha256",
    "validate_eligible_calendar",
]
