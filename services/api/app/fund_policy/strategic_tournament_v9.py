"""Strict validator for the additive strategic tournament v9 data-only schedule bundle."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v9-2026-08-08.json")
KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v9.py")
V7_KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v7.py")
CANONICAL_FILE_SHA256 = "172c55cd29bb004f49da376702d5d065555e156d79452b3a556df05944b9ec3a"
EXPECTED_KERNEL_SHA256 = "41fac67de038a3608c7c8468583454e65e105f393f43f681d5f97852b977e923"
EXPECTED_V7_KERNEL_SHA256 = "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "03ffcf8361d1cc275f81355aa170ab57d010028517e142636e69f4a7d57e9d2d"
EXPECTED_SCHEDULE_REGISTRY_SHA256 = "b6f9677463b5dc20450c5637638ceb6275b364c7968c7e0fd71452e79ca2510c"
EXPECTED_SCHEDULE_SHA256 = "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
EXPECTED_BINDINGS = {
    "rejected_v8_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v8-2026-08-08.json",
        "9e1b6d7d095ecff605361f74680948f511c80ee7571a20f014920511268c7d20",
        "rejected_predecessor_not_methodology_authority",
    ),
    "binding_v8_independent_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v8-independent-review-2026-08-08.json",
        "d987a551be46c471caeb19a1283edc489780737082ac6d834771e7904801c0b6",
        "exact_v9_schedule_data_remediation_requirements",
    ),
    "current_exact_date_snapshot": (
        "docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json",
        "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5",
        "current_execution_snapshot_not_reusable_eligibility_authority",
    ),
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "research_boundary",
    "canonical_schedule_registry", "complete_replay_digest",
    "projection_certificate_integrity", "preserved_execution_semantics",
    "full_and_compact_equivalence", "benchmark_contract", "calendar_blocker",
    "runtime_closure", "unresolved_gates", "authority",
}
EXPECTED_SECTION_SHA256 = {
    "bindings": "65d72e983d6682c2b858ede61fb5cfa26582a3449051e030968fffd16242b278",
    "research_boundary": "812a08ecfff6928485bc48d7f11653f92b1434a4707d24f2c56743943535bc5a",
    "canonical_schedule_registry": EXPECTED_SCHEDULE_REGISTRY_SHA256,
    "complete_replay_digest": "50e2af94cc4b0d5f4710d07a0d9104ef93020541a3c4a851510e824313fe2812",
    "projection_certificate_integrity": "985aa708c456af7b75ff8264698e3bcdba17b958fe7db696065bf45288565582",
    "preserved_execution_semantics": "73208c96c6902813157e47ccb419dba549a6eced46f6384c09fe0a8ad25dab38",
    "full_and_compact_equivalence": "4110edf5bbf870d9b25d720e1199dd153deb922cc401bd28d2f96cb1be45e07d",
    "benchmark_contract": "9ba4ec3d87cac1b72960d5b88825ac90e6d4634886ba504f4298a0e67bffdc37",
    "calendar_blocker": "e1553f6b229108accb1b4350f4071083dc94ae258206b31459b908550bf29feb",
    "runtime_closure": "2a4f765727662d253e68a739a170774d1f296d69787ee5f027b8201c9fbe949d",
    "unresolved_gates": "1c55a5c8c2c1f2bec10c12c697c7b24c25c82be52b27b778191350099296a9f9",
    "authority": "2ff5725aa6365a8808db082bf0ce0adf3cc074539d281fe98c8f21d138ef3dce",
}


class StrategicTournamentV9ValidationError(ValueError):
    """Raised when the exact v9 bundle or its closed semantics differ."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV9ValidationError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_sha256(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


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
    _require(path.is_file() and not path.is_symlink(), "canonical v9 artifact missing or unsafe")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical v9 byte hash mismatch")
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "canonical v9 artifact must be an object")
    return payload


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT) -> None:
    bindings = document.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "binding registry differs")
    root = repo_root.resolve()
    for binding_id, (relative, digest, role) in EXPECTED_BINDINGS.items():
        _require(bindings[binding_id] == {"path": relative, "sha256": digest, "role": role}, f"binding differs: {binding_id}")
        target = (repo_root / relative).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"unsafe binding: {binding_id}")
        _require(_sha256(target) == digest, f"bound bytes drifted: {binding_id}")
    for path, digest, label in (
        (KERNEL_PATH, EXPECTED_KERNEL_SHA256, "v9 kernel"),
        (V7_KERNEL_PATH, EXPECTED_V7_KERNEL_SHA256, "v7 transitive kernel"),
    ):
        target = (repo_root / path).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"{label} missing or unsafe")
        _require(_sha256(target) == digest, f"{label} exact bytes drifted")


def validate_runtime_closure(document: Mapping[str, Any]) -> None:
    from app.fund_policy.strategic_tournament_kernel_v9 import (
        runtime_semantics_manifest, runtime_semantics_sha256,
    )

    closure = document["runtime_closure"]
    _require(closure == {
        "kernel_path": str(KERNEL_PATH),
        "kernel_sha256": EXPECTED_KERNEL_SHA256,
        "runtime_semantics_manifest_sha256": EXPECTED_RUNTIME_SEMANTICS_SHA256,
        "v7_transitive_kernel_sha256": EXPECTED_V7_KERNEL_SHA256,
        "schedule_registry_section_sha256": EXPECTED_SCHEDULE_REGISTRY_SHA256,
        "exact_numpy_version": "2.1.3",
        "bundle_hash_closed": True,
    }, "runtime closure differs")
    manifest = runtime_semantics_manifest()
    _require(runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256, "runtime semantic manifest drifted")
    _require(manifest["schedule_registry_section_sha256"] == EXPECTED_SCHEDULE_REGISTRY_SHA256, "schedule registry closure differs")
    _require(manifest["schedule_dependency_model"] == "authenticated_canonical_JSON_data_only_no_runtime_schedule_generation", "runtime schedule model differs")
    _require(manifest["admissible_schedule_N"] == [172], "runtime admitted N differs")
    _require(manifest["arbitrary_caller_schedule_permitted"] is False, "caller schedule surface opened")
    _require(manifest["complete_digest_schema"] == document["complete_replay_digest"]["schema"], "digest schema differs")


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema differs")
    identity = {
        "schema_version": "9.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v9",
        "tournament_version": "v9",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_data_only_schedule_successor_candidate_pending_independent_review_calendar_resolution_and_owner_acceptance",
        "purpose": "remove_executable_schedule_generation_and_authentication_by_freezing_exact_fold_v4_schedule_bytes_as_reviewed_data_without_outcome_inference_calibration_practicality_or_operational_authority",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)
    for section, expected in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == expected, f"semantic section changed: {section}")
    registry = document["canonical_schedule_registry"]
    _require(registry["arbitrary_caller_schedule_permitted"] is False, "arbitrary schedules enabled")
    _require(registry["future_N_policy"] == "separately_generated_exact_schedule_artifact_and_independent_review_required", "future N gate weakened")
    _require(len(registry["entries"]) == 1, "unreviewed schedule entry added")
    entry = registry["entries"][0]
    _require(entry["n_returns"] == 172 and entry["fold_contract_version"] == "v4", "admitted schedule identity differs")
    _require(entry["schedule_sha256"] == EXPECTED_SCHEDULE_SHA256, "admitted schedule hash differs")
    _require(_section_sha256(entry["schedule"]) == EXPECTED_SCHEDULE_SHA256, "schedule payload differs")
    _require(len(entry["schedule"]["outer"]["folds"]) == 5 and len(entry["schedule"]["final"]["folds"]) == 2, "fold inventory differs")
    boundary = document["research_boundary"]
    _require(boundary["synthetic_finite_T_by_6_return_matrices_only"] is True, "synthetic boundary closed")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_finite_T_by_6_return_matrices_only"), "research boundary opened")
    blocker = document["calendar_blocker"]
    _require(blocker["current_exact_eligible_N"] == 148 and blocker["available_outer_folds"] == 3, "current calendar changed")
    _require(blocker["minimum_registered_N"] == 172 and blocker["minimum_additional_eligible_months"] == 24, "calendar blocker changed")
    _require(blocker["N148_execution"] == "fail_closed_before_target_estimation" and blocker["current_execution_authorized"] is False, "N148 gate opened")
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely passed")
    authority = document["authority"]
    _require(authority["synthetic_integrity_testing_authorized"] is True, "synthetic integrity testing disabled")
    _require(all(value is False for key, value in authority.items() if key != "synthetic_integrity_testing_authorized"), "operational authority opened")
    validate_runtime_closure(document)


def validate_preregistration(
    document: Mapping[str, Any] | None = None, *, repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from canonical v9 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "EXPECTED_KERNEL_SHA256",
    "EXPECTED_RUNTIME_SEMANTICS_SHA256", "EXPECTED_SCHEDULE_REGISTRY_SHA256",
    "PREREGISTRATION_PATH", "StrategicTournamentV9ValidationError",
    "load_canonical_preregistration", "validate_bound_files",
    "validate_preregistration", "validate_preregistration_semantics",
    "validate_runtime_closure",
]
