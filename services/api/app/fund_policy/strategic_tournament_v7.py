"""Strict validator for the results-blind strategic tournament v7 bundle."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v7-2026-08-08.json")
KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v7.py")
V6_KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v6.py")
CANONICAL_FILE_SHA256 = "34dc8e05ee7be8e247b715a9444b4104d3923ec96da9664a2ecca821ab966275"
EXPECTED_KERNEL_SHA256 = "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "87a32aa5bf4f7a1331bbc0b4c94f6d7b4c3b51836613a07efa91a252bdb18ecd"
EXPECTED_V6_KERNEL_SHA256 = "5c0f7f5596eb79b4958bb815b10e961963b95910d7a861a14e766a9106be7dd2"
EXPECTED_BINDINGS = {
    "accepted_fold_v4": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "accepted_date_only_schedule_contract"),
    "rejected_v6_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v6-2026-08-08.json", "c54c3a84751095d4edb3fb4f1de70154b814890d70813b198aa186080838ffbd", "rejected_predecessor_not_methodology_authority"),
    "binding_v6_independent_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v6-independent-review-2026-08-08.json", "9f0afbc554cbd20f6360ff96cc5aa37e5c7bca6f6ddc8f898a1e5c2e382c1340", "exact_v7_remediation_requirements"),
    "current_exact_date_snapshot": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json", "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5", "current_execution_snapshot_not_reusable_eligibility_authority"),
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "research_boundary",
    "calendar_and_runtime_authentication", "calendar_feasibility",
    "universe_registry_and_accounting", "projection_contract",
    "selection_and_ledger_correction", "batch_failure_contract",
    "calibration_oriented_path", "runtime_closure", "unresolved_gates", "authority",
}
EXPECTED_SECTION_SHA256 = {
    "bindings": "967b822fb667731eb907289bec8f7622a9ceb3f0ab56280fa20cdea16c9a8291",
    "research_boundary": "4e7cba97b7a2c22280ed1c70f2df2f4b483899259f196f8bd78d6d15eb237cb1",
    "calendar_and_runtime_authentication": "6d443b774312996b3d01188fb3429ea7b4625823a9c40343bc2c1c7ad763e43e",
    "calendar_feasibility": "6f176027174d24edb05ee7f4e4c362d862f257c674b7932b634c7467daa84279",
    "universe_registry_and_accounting": "3d339c0fa67e15bcb9ca929fd360dcba55799fde6b18ba99e1409b375dd963bf",
    "projection_contract": "2e66b1275a91dee9eb133c1d83e8097e9df277a543eee42fe040f64c0c0790e8",
    "selection_and_ledger_correction": "c818469ceeaae69e81bb1f940b177b2af9b5b1ec377b211696f81456959c71b6",
    "batch_failure_contract": "3d84d67754617ffa69372759de5c1781569add4cea0ac5ca30e1f2c90d40884d",
    "calibration_oriented_path": "246d19977f1394f22f018c2c2affbeefb68087824d1a8cb2efe8b93bdee1ef71",
    "runtime_closure": "09a772881c018898bea7bb660b57c0aa0ffaafd8e1f6dfa5de95d641c8751498",
    "unresolved_gates": "ec1405e36fdaf3ee290f7194969683f8ea5421abf7155a81730dbd12beee5820",
    "authority": "557c6e69d90d53b89a4325db953ae2e07cdb43517e5028cffc2580341918f7a2",
}


class StrategicTournamentV7ValidationError(ValueError):
    """Raised when the v7 bundle differs from its frozen contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV7ValidationError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_sha256(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _finite(value: Any, path: str = "document") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        _require(math.isfinite(float(value)), f"{path} contains a nonfinite number")
    elif isinstance(value, Mapping):
        for key, child in value.items():
            _finite(child, f"{path}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, child in enumerate(value):
            _finite(child, f"{path}[{index}]")


def load_canonical_preregistration(*, repo_root: Path = REPOSITORY_ROOT) -> dict[str, Any]:
    path = repo_root / PREREGISTRATION_PATH
    _require(path.is_file() and not path.is_symlink(), "canonical v7 artifact missing or unsafe")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical v7 byte hash mismatch")
    document = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(document, dict), "canonical v7 artifact must be an object")
    return document


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT) -> None:
    bindings = _mapping(document.get("bindings"), "bindings")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "binding registry is not exact")
    root = repo_root.resolve()
    for binding_id, (relative, digest, role) in EXPECTED_BINDINGS.items():
        _require(bindings[binding_id] == {"path": relative, "sha256": digest, "role": role}, f"binding changed: {binding_id}")
        target = (repo_root / relative).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"unsafe binding: {binding_id}")
        _require(_sha256(target) == digest, f"bound file drift: {binding_id}")
    kernel = (repo_root / KERNEL_PATH).resolve()
    v6_kernel = (repo_root / V6_KERNEL_PATH).resolve()
    _require(kernel.is_relative_to(root) and kernel.is_file() and not kernel.is_symlink(), "v7 kernel missing or unsafe")
    _require(v6_kernel.is_relative_to(root) and v6_kernel.is_file() and not v6_kernel.is_symlink(), "v6 transitive kernel missing or unsafe")
    _require(_sha256(kernel) == EXPECTED_KERNEL_SHA256, "v7 kernel exact bytes drifted")
    _require(_sha256(v6_kernel) == EXPECTED_V6_KERNEL_SHA256, "v6 transitive kernel exact bytes drifted")


def validate_runtime_closure(document: Mapping[str, Any]) -> None:
    from app.fund_policy.strategic_tournament_kernel_v7 import (
        runtime_semantics_manifest, runtime_semantics_sha256, verify_fold_v4_runtime,
    )

    closure = _mapping(document["runtime_closure"], "runtime closure")
    _require(closure == {
        "kernel_path": str(KERNEL_PATH), "kernel_sha256": EXPECTED_KERNEL_SHA256,
        "runtime_semantics_manifest_sha256": EXPECTED_RUNTIME_SEMANTICS_SHA256,
        "v6_transitive_kernel_sha256": EXPECTED_V6_KERNEL_SHA256,
        "fold_v4_module_and_callable_hashes_bound": True,
        "exact_numpy_version": "2.1.3", "bundle_hash_closed": True,
    }, "runtime closure changed")
    manifest = runtime_semantics_manifest()
    _require(runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256, "runtime semantic manifest drifted")
    calendar = document["calendar_and_runtime_authentication"]
    projection = document["projection_contract"]
    registry = document["universe_registry_and_accounting"]
    _require(manifest["fold_v4_module_sha256"] == calendar["fold_v4_module_sha256"], "fold module runtime binding differs")
    _require(manifest["fold_v4_scheduler_source_sha256"] == calendar["fold_v4_scheduler_source_sha256"], "fold source runtime binding differs")
    _require(manifest["fold_v4_scheduler_code_sha256"] == calendar["fold_v4_scheduler_code_sha256"], "fold code runtime binding differs")
    _require(manifest["projection_primal_tolerance"] == projection["primal_feasibility_tolerance"], "projection primal tolerance differs")
    _require(manifest["projection_iterate_tolerance"] == projection["iterate_residual_tolerance"], "projection iterate tolerance differs")
    _require(manifest["projection_correction_tolerance"] == projection["correction_residual_tolerance"], "projection correction tolerance differs")
    _require(manifest["projection_max_iterations"] == projection["maximum_iterations"], "projection iteration cap differs")
    _require(manifest["family_ids"] == registry["ordered_family_ids"], "family runtime registry differs")
    _require(len(manifest["configuration_ids"]) == registry["total_configurations"] == 45, "configuration registry differs")
    verify_fold_v4_runtime()


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema is not exact")
    identity = {
        "schema_version": "7.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v7",
        "tournament_version": "v7", "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_synthetic_successor_candidate_pending_independent_review_calendar_feasibility_power_calibration_and_owner_acceptance",
        "purpose": "remediate_the_exact_rejected_v6_projection_runtime_binding_ledger_batch_and_calibration_architecture_without_outcome_inference_or_operational_authority",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)
    for section, expected in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == expected, f"semantic section changed: {section}")
    boundary = document["research_boundary"]
    _require(boundary["synthetic_finite_T_by_6_return_matrices_only"] is True, "synthetic boundary closed")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_finite_T_by_6_return_matrices_only"), "research boundary opened")
    calendar = document["calendar_feasibility"]
    _require(calendar == {
        "required_outer_folds": 5, "current_exact_eligible_N": 148,
        "current_available_outer_folds": 3, "minimum_registered_N": 172,
        "minimum_additional_eligible_months": 24,
        "N148_execution": "fail_closed_before_target_estimation", "blocker_preserved": True,
    }, "calendar blocker changed")
    projection = document["projection_contract"]
    _require(projection["stopping_rule"].startswith("all_three_primal_iterate_and_correction"), "projection certificate weakened")
    _require(projection["premature_primal_only_or_iterate_only_stopping_permitted"] is False, "premature projection stop enabled")
    selection = document["selection_and_ledger_correction"]
    _require(selection["failed_nonselected_candidate_marked_valid"] is False, "failed candidate ledger bug enabled")
    batch = document["batch_failure_contract"]
    _require(batch["string_or_nonconvertible_matrix_escapes_non_fail_fast"] is False, "ordinary batch failure escapes")
    calibration = document["calibration_oriented_path"]
    _require(calibration["full_calibration_feasibility_claim"] is False and calibration["throughput_claim_portable_across_hosts"] is False, "calibration claim overstated")
    _require(calibration["benchmark_result"]["exact_result_equivalence"] is True, "cache benchmark lacks equivalence")
    _require(calibration["benchmark_result"]["measured_speedup"] > 2.0, "component acceleration is not material")
    _require(calibration["two_replication_process_benchmark"]["measured_speedup"] > 1.5, "process acceleration is not material")
    _require(calibration["two_replication_process_benchmark"]["record_hashes_equal"] is True, "parallel replay equivalence failed")
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely passed")
    authority = document["authority"]
    _require(authority["synthetic_kernel_testing_authorized"] is True, "synthetic testing disabled")
    _require(all(value is False for key, value in authority.items() if key != "synthetic_kernel_testing_authorized"), "operational authority opened")
    validate_runtime_closure(document)


def validate_preregistration(
    document: Mapping[str, Any] | None = None, *, repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from canonical v7 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "EXPECTED_KERNEL_SHA256",
    "EXPECTED_RUNTIME_SEMANTICS_SHA256", "PREREGISTRATION_PATH",
    "StrategicTournamentV7ValidationError", "load_canonical_preregistration",
    "validate_bound_files", "validate_preregistration",
    "validate_preregistration_semantics", "validate_runtime_closure",
]
