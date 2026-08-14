"""Strict validator for the bounded strategic tournament v8 integrity bundle."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v8-2026-08-08.json")
KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v8.py")
V7_KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v7.py")
CANONICAL_FILE_SHA256 = "9e1b6d7d095ecff605361f74680948f511c80ee7571a20f014920511268c7d20"
EXPECTED_KERNEL_SHA256 = "30dbd98b030d2d71bf6e9eed4dc34dddbc473fb37ccbec8915692fceda619510"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "c229e4330bd96f28dfceb0ad2f295f6708b037730559cb413a15a3a4c03a3ede"
EXPECTED_V7_KERNEL_SHA256 = "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"
EXPECTED_BINDINGS = {
    "rejected_v7_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v7-2026-08-08.json", "34dc8e05ee7be8e247b715a9444b4104d3923ec96da9664a2ecca821ab966275", "rejected_predecessor_not_methodology_authority"),
    "binding_v7_independent_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v7-independent-review-2026-08-08.json", "cc199f005a8077207c4770f8c1f0e1e0e926a968af7d44e24b0e942811be5e08", "exact_v8_integrity_remediation_requirements"),
    "current_exact_date_snapshot": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json", "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5", "current_execution_snapshot_not_reusable_eligibility_authority"),
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "research_boundary",
    "internal_schedule_integrity", "complete_replay_digest",
    "projection_certificate_integrity", "preserved_execution_semantics",
    "full_and_compact_equivalence", "benchmark_contract", "calendar_blocker",
    "runtime_closure", "unresolved_gates", "authority",
}
EXPECTED_SECTION_SHA256 = {
    "bindings": "c86534c9d50ee330249ea676b2d7ae480a275130d9cf3190cde3b536ccb12f61",
    "research_boundary": "812a08ecfff6928485bc48d7f11653f92b1434a4707d24f2c56743943535bc5a",
    "internal_schedule_integrity": "d23db13daedb2660afc057a4533a8b5d6b4cc72529b6c845614eb0161fd659a1",
    "complete_replay_digest": "7149d95551d765947607eeadb0609254d2c48219e80fb2799ad038d0e9dbdddb",
    "projection_certificate_integrity": "985aa708c456af7b75ff8264698e3bcdba17b958fe7db696065bf45288565582",
    "preserved_execution_semantics": "1f26a5ae217f68fa317a80d95f559864cc3d66b52d4b8592e8e7e5d67be5517d",
    "full_and_compact_equivalence": "57a399345d894a00fe74daeff0e04802ef9a351522804c65528fcfcd87faef85",
    "benchmark_contract": "c7ba08ee7d917a7551f9fa307f091f28d0299e13fb534fb8fe6e94c210c4e337",
    "calendar_blocker": "e1553f6b229108accb1b4350f4071083dc94ae258206b31459b908550bf29feb",
    "runtime_closure": "1cb385b6b48fcba9756189e0a9737bde2fec1bfc9bd3e72c2bbde4607b855137",
    "unresolved_gates": "b66c025b222936ff45636bfbd09d2baf3bb44a8c4544a05b83c9871f725b3b8d",
    "authority": "2ff5725aa6365a8808db082bf0ce0adf3cc074539d281fe98c8f21d138ef3dce",
}


class StrategicTournamentV8ValidationError(ValueError):
    """Raised when the exact v8 integrity bundle differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV8ValidationError(message)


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
    _require(path.is_file() and not path.is_symlink(), "canonical v8 artifact missing or unsafe")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical v8 byte hash mismatch")
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "canonical v8 artifact must be an object")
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
    kernel = (repo_root / KERNEL_PATH).resolve()
    v7_kernel = (repo_root / V7_KERNEL_PATH).resolve()
    _require(kernel.is_relative_to(root) and kernel.is_file() and not kernel.is_symlink(), "v8 kernel missing or unsafe")
    _require(v7_kernel.is_relative_to(root) and v7_kernel.is_file() and not v7_kernel.is_symlink(), "v7 transitive kernel missing or unsafe")
    _require(_sha256(kernel) == EXPECTED_KERNEL_SHA256, "v8 kernel exact bytes drifted")
    _require(_sha256(v7_kernel) == EXPECTED_V7_KERNEL_SHA256, "v7 transitive kernel exact bytes drifted")


def validate_runtime_closure(document: Mapping[str, Any]) -> None:
    from app.fund_policy.strategic_tournament_kernel_v8 import (
        runtime_semantics_manifest, runtime_semantics_sha256,
        verify_internal_scheduler_runtime,
    )

    closure = document["runtime_closure"]
    _require(closure == {
        "kernel_path": str(KERNEL_PATH), "kernel_sha256": EXPECTED_KERNEL_SHA256,
        "runtime_semantics_manifest_sha256": EXPECTED_RUNTIME_SEMANTICS_SHA256,
        "v7_transitive_kernel_sha256": EXPECTED_V7_KERNEL_SHA256,
        "exact_numpy_version": "2.1.3", "bundle_hash_closed": True,
    }, "runtime closure differs")
    manifest = runtime_semantics_manifest()
    _require(runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256, "runtime semantic manifest drifted")
    schedule = document["internal_schedule_integrity"]
    digest = document["complete_replay_digest"]
    certificate = document["projection_certificate_integrity"]
    _require(manifest["internal_scheduler_source_sha256"] == schedule["internal_scheduler_source_sha256"], "scheduler source closure differs")
    _require(manifest["internal_scheduler_code_sha256"] == schedule["internal_scheduler_code_sha256"], "scheduler code closure differs")
    _require(manifest["complete_digest_schema"] == digest["schema"], "complete digest schema differs")
    _require(manifest["complete_digest_sections"] == digest["sections"], "complete digest sections differ")
    _require(manifest["projection_certificate_fields"] == certificate["fields"], "certificate fields differ")
    verify_internal_scheduler_runtime()


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema differs")
    identity = {
        "schema_version": "8.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v8",
        "tournament_version": "v8", "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_bounded_integrity_successor_candidate_pending_independent_review_calendar_resolution_and_owner_acceptance",
        "purpose": "close_the_exact_v7_schedule_dependency_digest_and_projection_certificate_integrity_findings_without_outcome_inference_calibration_practicality_or_operational_authority",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)
    for section, expected in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == expected, f"semantic section changed: {section}")
    boundary = document["research_boundary"]
    _require(boundary["synthetic_finite_T_by_6_return_matrices_only"] is True, "synthetic boundary closed")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_finite_T_by_6_return_matrices_only"), "research boundary opened")
    schedule = document["internal_schedule_integrity"]
    _require(schedule["imported_scheduler_or_helper_dependency"] is False and schedule["helper_global_resolution_at_call_time"] is False, "scheduler dependency closure weakened")
    digest = document["complete_replay_digest"]
    _require(digest["identity_only_digest_permitted"] is False and digest["different_economic_ledgers_with_same_identity_must_hash_differently"] is True, "digest integrity weakened")
    certificate = document["projection_certificate_integrity"]
    _require(certificate["fabricated_zero_iterations_or_residuals_permitted"] is False, "synthetic cache certificate enabled")
    benchmark = document["benchmark_contract"]
    _require(benchmark["reports_observed_runtime"] is True, "benchmark runtime omitted")
    _require(benchmark["calibration_practicality_claim"] is False and benchmark["extrapolation_authorized"] is False, "benchmark overclaims practicality")
    blocker = document["calendar_blocker"]
    _require(blocker["current_exact_eligible_N"] == 148 and blocker["available_outer_folds"] == 3, "current calendar changed")
    _require(blocker["minimum_registered_N"] == 172 and blocker["minimum_additional_eligible_months"] == 24, "calendar blocker changed")
    _require(blocker["current_execution_authorized"] is False, "N148 execution opened")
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
        _require(candidate == canonical, "document differs from canonical v8 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "EXPECTED_KERNEL_SHA256",
    "EXPECTED_RUNTIME_SEMANTICS_SHA256", "PREREGISTRATION_PATH",
    "StrategicTournamentV8ValidationError", "load_canonical_preregistration",
    "validate_bound_files", "validate_preregistration",
    "validate_preregistration_semantics", "validate_runtime_closure",
]
