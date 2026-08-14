"""Strict full-file validator for strategic tournament v10."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v10-2026-08-08.json")
KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v10.py")
V7_KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v7.py")
CANONICAL_FILE_SHA256 = "882e55901d5e2d065737943d06c57c58fde6f73c7a18ff6e71f9c065f309342c"
EXPECTED_KERNEL_SHA256 = "2513f1d8e4747963dc737289414d5a1b105ae86a18e68dc89dd1d3b375681f54"
EXPECTED_V7_KERNEL_SHA256 = "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "91a7637799075a04f0232a7c9dd076afd3453bc236cf633cf9a09c8cac588073"
EXPECTED_SCHEDULE_REGISTRY_SHA256 = "b6f9677463b5dc20450c5637638ceb6275b364c7968c7e0fd71452e79ca2510c"
EXPECTED_SCHEDULE_SHA256 = "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb"
EXPECTED_BINDINGS = {
    "rejected_v9_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v9-2026-08-08.json",
        "172c55cd29bb004f49da376702d5d065555e156d79452b3a556df05944b9ec3a",
        "rejected_predecessor_not_methodology_authority",
    ),
    "binding_v9_independent_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v9-independent-review-2026-08-08.json",
        "ade18277bea9aef05d957318c4ac257c035f450441033b5537c59bdec5b9dc68",
        "exact_v10_full_file_authentication_remediation_requirements",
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
    "exact_artifact_authentication", "canonical_schedule_registry",
    "complete_replay_digest", "projection_certificate_integrity",
    "preserved_execution_semantics", "full_and_compact_equivalence",
    "benchmark_contract", "calendar_blocker", "runtime_closure",
    "unresolved_gates", "authority",
}
EXPECTED_SECTION_SHA256 = {
    "bindings": "ea19f8e489cc522e4784925e953aff06eabb521c9c18e887e8b9e4156687b142",
    "research_boundary": "812a08ecfff6928485bc48d7f11653f92b1434a4707d24f2c56743943535bc5a",
    "exact_artifact_authentication": "0ec5c5a71555bdf5a712b1a935ea54f095b8d86b89ca8ef2a2b72fbeb130e948",
    "canonical_schedule_registry": EXPECTED_SCHEDULE_REGISTRY_SHA256,
    "complete_replay_digest": "50e2af94cc4b0d5f4710d07a0d9104ef93020541a3c4a851510e824313fe2812",
    "projection_certificate_integrity": "985aa708c456af7b75ff8264698e3bcdba17b958fe7db696065bf45288565582",
    "preserved_execution_semantics": "f9a96578bb3a36e4ca5de3f647da0e044ca50be3dd78caf44e12aeaa392a41f1",
    "full_and_compact_equivalence": "97992c8faab8deb7e3e7597700c6fcb8caefc30f98fde50e60c6a13f7abe7807",
    "benchmark_contract": "00ec666fd27c167298cca209831197a9304c04524cacb7c6615086fbe504bcbd",
    "calendar_blocker": "e1553f6b229108accb1b4350f4071083dc94ae258206b31459b908550bf29feb",
    "runtime_closure": "f3d4c7837331c1db145a2beb8bdf67aa8fd2c36e43b532a56b68146afe7c8a1a",
    "unresolved_gates": "8d3fcc2c5a304ec1fef8901a3c1e47df4b18412139b867631d96d616c79c47f6",
    "authority": "2ff5725aa6365a8808db082bf0ce0adf3cc074539d281fe98c8f21d138ef3dce",
}


class StrategicTournamentV10ValidationError(ValueError):
    """Raised when v10 bytes, strict JSON, or closed semantics differ."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV10ValidationError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_sha256(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrategicTournamentV10ValidationError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_nonfinite(token: str) -> None:
    raise StrategicTournamentV10ValidationError(f"nonfinite JSON token: {token}")


def strict_json_loads(raw: bytes) -> dict[str, Any]:
    try:
        text = raw.decode("ascii")
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite,
        )
    except StrategicTournamentV10ValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise StrategicTournamentV10ValidationError("strict canonical JSON parse failed") from exc
    _require(isinstance(value, dict), "canonical v10 artifact must be an object")
    return value


def _canonical_bytes(document: Mapping[str, Any]) -> bytes:
    try:
        text = json.dumps(
            document, indent=2, ensure_ascii=True, allow_nan=False,
        ) + "\n"
        return text.encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise StrategicTournamentV10ValidationError("canonical JSON serialization failed") from exc


def _read_regular_nofollow(path: Path) -> bytes:
    _require(not path.is_symlink(), "canonical v10 artifact symlink rejected")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise StrategicTournamentV10ValidationError("canonical v10 artifact open failed") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), "canonical v10 artifact is not a regular file")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(descriptor)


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
    raw = _read_regular_nofollow(path)
    _require(hashlib.sha256(raw).hexdigest() == CANONICAL_FILE_SHA256, "canonical v10 exact full-file hash mismatch")
    document = strict_json_loads(raw)
    _require(_canonical_bytes(document) == raw, "canonical v10 exact-byte serialization mismatch")
    return document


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
        (KERNEL_PATH, EXPECTED_KERNEL_SHA256, "v10 kernel"),
        (V7_KERNEL_PATH, EXPECTED_V7_KERNEL_SHA256, "v7 transitive kernel"),
    ):
        target = (repo_root / path).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"{label} missing or unsafe")
        _require(_sha256(target) == digest, f"{label} exact bytes drifted")


def validate_runtime_closure(document: Mapping[str, Any]) -> None:
    from app.fund_policy.strategic_tournament_kernel_v10 import (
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
    _require(manifest["executor_shared_full_file_validator_required"] is True, "executor validator gate differs")
    _require(manifest["complete_digest_schema"] == "strategic-tournament-v9-complete-replay:v1", "v9 digest schema changed")
    _require(manifest["benchmark_calibration_practicality_claim"] is False, "runtime practicality overclaimed")
    _require(manifest["benchmark_extrapolation_authorized"] is False, "runtime extrapolation opened")


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema differs")
    identity = {
        "schema_version": "10.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v10",
        "tournament_version": "v10",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_exact_byte_schedule_successor_candidate_pending_independent_review_calendar_resolution_and_owner_acceptance",
        "purpose": "close_the_exact_v9_execution_path_artifact_authentication_finding_without_changing_schedules_numerics_digests_calendar_gates_or_operational_authority",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)
    for section, expected in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == expected, f"semantic section changed: {section}")
    authentication = document["exact_artifact_authentication"]
    _require(all(authentication[key] is True for key in (
        "raw_hash_before_parse", "duplicate_object_keys_rejected_at_every_depth",
        "canonical_exact_byte_equality_required", "whitespace_drift_rejected",
        "object_key_reordering_rejected", "numeric_representation_drift_rejected",
        "symlink_substitution_rejected",
        "executor_invokes_same_full_file_validator_before_schedule_use",
        "post_parse_registry_hash_only_is_insufficient",
    )), "exact artifact authentication weakened")
    registry = document["canonical_schedule_registry"]
    _require(registry["arbitrary_caller_schedule_permitted"] is False, "arbitrary schedules enabled")
    _require(len(registry["entries"]) == 1, "unreviewed schedule entry added")
    entry = registry["entries"][0]
    _require(entry["n_returns"] == 172 and entry["fold_contract_version"] == "v4", "admitted schedule identity differs")
    _require(entry["schedule_sha256"] == EXPECTED_SCHEDULE_SHA256, "schedule hash differs")
    _require(_section_sha256(entry["schedule"]) == EXPECTED_SCHEDULE_SHA256, "schedule payload differs")
    blocker = document["calendar_blocker"]
    _require(blocker["current_exact_eligible_N"] == 148 and blocker["available_outer_folds"] == 3, "current calendar changed")
    _require(blocker["minimum_registered_N"] == 172 and blocker["minimum_additional_eligible_months"] == 24, "calendar blocker changed")
    _require(blocker["N148_execution"] == "fail_closed_before_target_estimation" and blocker["current_execution_authorized"] is False, "N148 gate opened")
    benchmark = document["benchmark_contract"]
    _require(benchmark["runtime_practicality_status"] == "P2_unresolved_capacity_gate", "P2 runtime status changed")
    _require(benchmark["calibration_practicality_claim"] is False and benchmark["extrapolation_authorized"] is False, "runtime practicality overclaimed")
    boundary = document["research_boundary"]
    _require(boundary["synthetic_finite_T_by_6_return_matrices_only"] is True, "synthetic boundary closed")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_finite_T_by_6_return_matrices_only"), "research boundary opened")
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely passed")
    authority = document["authority"]
    _require(authority["synthetic_integrity_testing_authorized"] is True, "synthetic testing disabled")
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
        _require(candidate == canonical, "document differs from canonical v10 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


def validate_schedule_artifact_for_execution(*, repo_root: Path = REPOSITORY_ROOT) -> dict[str, Any]:
    """The executor's only schedule-artifact entry point: full exact validation."""
    return validate_preregistration(repo_root=repo_root)


__all__ = [
    "CANONICAL_FILE_SHA256", "EXPECTED_KERNEL_SHA256",
    "EXPECTED_RUNTIME_SEMANTICS_SHA256", "EXPECTED_SCHEDULE_REGISTRY_SHA256",
    "PREREGISTRATION_PATH", "StrategicTournamentV10ValidationError",
    "load_canonical_preregistration", "strict_json_loads", "validate_bound_files",
    "validate_preregistration", "validate_preregistration_semantics",
    "validate_runtime_closure", "validate_schedule_artifact_for_execution",
]
