"""Strict validator for the results-blind strategic tournament v6 bundle."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v6-2026-08-08.json")
KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v6.py")
CANONICAL_FILE_SHA256 = "c54c3a84751095d4edb3fb4f1de70154b814890d70813b198aa186080838ffbd"
EXPECTED_KERNEL_SHA256 = "5c0f7f5596eb79b4958bb815b10e961963b95910d7a861a14e766a9106be7dd2"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "c66abac9a20f83532bb964687eccefb3442e9aca9ea37d1d7b9dc07bec4cf00b"
EXPECTED_BINDINGS = {
    "accepted_fold_v4": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "accepted_date_only_schedule_function_authority"),
    "accepted_fold_v4_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json", "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54", "independent_acceptance_of_fold_v4_date_only_scope"),
    "rejected_v5_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v5-2026-08-08.json", "66463eecff4d41d2194e06c5cee8a72d14edefce9e925703433bad3874c7c436", "rejected_predecessor_not_methodology_authority"),
    "binding_v5_independent_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v5-independent-review-2026-08-08.json", "f616c38b549282010faa6d060dd0e82e80c5ea7cb0243a53fadd4b7b0ab9195b", "exact_v6_remediation_requirements"),
    "current_exact_date_snapshot": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json", "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5", "current_execution_snapshot_not_reusable_eligibility_authority"),
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "research_boundary",
    "calendar_contract", "universe_and_registry", "projection_and_gates",
    "path_accounting", "selection_and_failure_semantics", "ledger_contract",
    "batch_api", "runtime_closure", "unresolved_gates", "authority",
}
EXPECTED_SECTION_SHA256 = {
    "research_boundary": "12bf1bd02647bfc030211a755310b58f7147a0828beba7467c1a360d7efeac15",
    "calendar_contract": "e46132ece0767623fb797c7a4f660668741fe24b6b351085e438af69423b98a8",
    "universe_and_registry": "e942d4129c82bf910eda49685715f89197321aa3cd2a3d9ccb2a8fa74552eb0e",
    "projection_and_gates": "271861664d6a78ed92201f72ddf96d802aeaef243b4955a7f1b2fa35525d2f84",
    "path_accounting": "9ce6e5fc9a4f86919953f19e413e445229afa57b2481aefbc8c8946f0f6378c4",
    "selection_and_failure_semantics": "4a9a4213744de86ee3366e1c3535024ff8b69a7c40963c36546b8c63c999b601",
    "ledger_contract": "42ae22a039477965dca947f69b50f0e223dcfdbb6ff6222367d811869094bb1e",
    "batch_api": "59a35e11f06bd5dbe01ce4ee168b6f775fbffb30c733e306ccba7326cff02c1f",
    "runtime_closure": "6769dccfe2d5fed689c0629ee603ea4b9680ef6f0c21ed319541e1a80e624898",
    "unresolved_gates": "0fdfaa5b85372dc69144d20e3bc4f196c7c7c11f6cb5684a77acad21db6abf4e",
    "authority": "31d5088bd64a13d84db883e5ee2a4a04144eaa4efc0c546b5b358fa4134c3e32",
}


class StrategicTournamentV6ValidationError(ValueError):
    """Raised when the v6 bundle differs from its frozen contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV6ValidationError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_sha256(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _sequence(value: Any, name: str) -> Sequence[Any]:
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes)), f"{name} must be an array")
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
    _require(path.is_file() and not path.is_symlink(), "canonical v6 artifact missing or unsafe")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical v6 byte hash mismatch")
    document = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(document, dict), "canonical v6 artifact must be an object")
    return document


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT) -> None:
    bindings = _mapping(document.get("bindings"), "bindings")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "binding registry is not exact")
    root = repo_root.resolve()
    for binding_id, (relative, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative, "sha256": digest, "role": role}
        _require(bindings[binding_id] == expected, f"binding changed: {binding_id}")
        target = (repo_root / relative).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"unsafe binding: {binding_id}")
        _require(_sha256(target) == digest, f"bound file drift: {binding_id}")
    kernel = (repo_root / KERNEL_PATH).resolve()
    _require(kernel.is_relative_to(root) and kernel.is_file() and not kernel.is_symlink(), "v6 kernel missing or unsafe")
    _require(_sha256(kernel) == EXPECTED_KERNEL_SHA256, "v6 kernel exact bytes drifted")


def validate_runtime_closure(document: Mapping[str, Any]) -> None:
    from app.fund_policy.strategic_tournament_kernel_v6 import runtime_semantics_manifest, runtime_semantics_sha256

    closure = _mapping(document["runtime_closure"], "runtime closure")
    _require(closure == {
        "kernel_path": str(KERNEL_PATH),
        "kernel_sha256": EXPECTED_KERNEL_SHA256,
        "runtime_semantics_manifest_sha256": EXPECTED_RUNTIME_SEMANTICS_SHA256,
        "validator_must_compare_full_runtime_manifest_to_contract_constants": True,
        "exact_numpy_version": "2.1.3",
        "bundle_hash_closed": True,
    }, "runtime closure changed")
    manifest = runtime_semantics_manifest()
    _require(runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256, "runtime semantic manifest drifted")
    universe = document["universe_and_registry"]
    projection = document["projection_and_gates"]
    accounting = document["path_accounting"]
    ledger = document["ledger_contract"]
    calendar_contract = document["calendar_contract"]
    _require(manifest["ordered_sleeves"] == universe["ordered_sleeves"], "runtime sleeve order differs")
    _require(manifest["family_ids"] == universe["ordered_family_ids"], "runtime family order differs")
    counts = [sum(configuration.startswith(f"{family}__") for configuration in manifest["configuration_ids"]) for family in manifest["family_ids"]]
    _require(counts == universe["configuration_counts"] and len(manifest["configuration_ids"]) == universe["total_configurations"] == 45, "runtime registry differs")
    _require(manifest["bounds"] == universe["sleeve_bounds"], "runtime bounds differ")
    _require(manifest["initial_holdings"] == universe["common_initial_holdings"], "runtime initialization differs")
    _require(manifest["required_outer_folds"] == calendar_contract["required_outer_folds"] == 5, "runtime outer fold count differs")
    _require(manifest["projection_tolerance"] == projection["projection_tolerance"], "runtime projection tolerance differs")
    _require(manifest["projection_max_iterations"] == projection["projection_max_iterations"], "runtime projection iteration cap differs")
    _require(manifest["cost_rate"] == accounting["one_way_cost_rate"], "runtime cost differs")
    _require(manifest["ledger_schema"] == ledger["fields"], "runtime ledger schema differs")


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema is not exact")
    identity = {
        "schema_version": "6.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v6",
        "tournament_version": "v6",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_synthetic_successor_candidate_pending_independent_review_calendar_feasibility_power_calibration_and_owner_acceptance",
        "purpose": "remediate_the_rejected_v5_synthetic_executor_without_accessing_outcomes_or_running_inference_power_allocation_orders_or_trades",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)
    for section, expected in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == expected, f"semantic section changed: {section}")
    boundary = _mapping(document["research_boundary"], "research boundary")
    _require(boundary["synthetic_finite_T_by_6_return_matrices_only"] is True, "synthetic boundary closed")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_finite_T_by_6_return_matrices_only"), "research boundary opened")
    calendar_contract = _mapping(document["calendar_contract"], "calendar contract")
    _require(calendar_contract["arbitrary_or_manual_schedules_permitted"] is False, "manual schedules opened")
    _require(calendar_contract["current_snapshot_N"] == 148 and calendar_contract["current_snapshot_available_outer_folds"] == 3, "current calendar snapshot changed")
    _require(calendar_contract["minimum_N_for_registered_five_folds"] == 172 and calendar_contract["current_snapshot_executable"] is False, "calendar feasibility misstated")
    selection = _mapping(document["selection_and_failure_semantics"], "selection semantics")
    _require(selection["family_freeze"] == "exactly_one_valid_family_before_any_final_selection", "family freeze changed")
    _require(selection["incomplete_family_rule"].startswith("family_abstains"), "incomplete family fallback enabled")
    ledger = _mapping(document["ledger_contract"], "ledger contract")
    _require(ledger["retain_all_inner_candidates"] is True and ledger["retain_all_nonselected_final_candidates"] is True, "candidate paths omitted")
    _require(ledger["failed_and_nonselected_events_omitted"] is False, "failed path omission enabled")
    _require(document["batch_api"]["calibration_feasibility_claim"] is False, "calibration feasibility claimed")
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely passed")
    authority = _mapping(document["authority"], "authority")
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
        _require(candidate == canonical, "document differs from canonical v6 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "EXPECTED_KERNEL_SHA256",
    "EXPECTED_RUNTIME_SEMANTICS_SHA256", "PREREGISTRATION_PATH",
    "StrategicTournamentV6ValidationError", "load_canonical_preregistration",
    "validate_bound_files", "validate_preregistration",
    "validate_preregistration_semantics", "validate_runtime_closure",
]
