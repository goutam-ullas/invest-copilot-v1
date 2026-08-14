"""Strict validator for the separately preregistered v11 N=148 research design."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path(
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-2026-08-08.json"
)
KERNEL_PATH = Path(
    "services/api/app/fund_policy/strategic_tournament_kernel_v11_low_data.py"
)
CANONICAL_FILE_SHA256 = "007d080b662b3e29edad05b39bd3ea82ec111f5cb18aa8f36b520bea6f8ef2dc"
EXPECTED_KERNEL_SHA256 = "55e1b653aef5623f095e078f8298f7a788682013b2636520bb854afb0df0791b"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "4c448b3fa5aad8af2a954afccf7cdaad74366426f195aec4b63ef561d7c4d2c5"
EXPECTED_SCHEDULE_SHA256 = "c02faeb17724ca6cf333a2a5beb2ab7f0137cc85286e1a500c4ead397e9908da"
MAXIMUM_ARTIFACT_BYTES = 1_000_000
EXPECTED_BINDINGS = {
    "accepted_v10_independent_review": {
        "path": "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json",
        "sha256": "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6",
        "role": "accepted_synthetic_executor_foundation_and_exact_v10_package_binding",
    },
    "exact_date_v2_independent_review": {
        "path": "docs/fund/stage3-stage4-exact-date-eligibility-v2-independent-review-2026-08-08.json",
        "sha256": "d98182d5eb4d880a8b64631c6979d26ed390f22344d59b5094843087276c7952",
        "role": "accepted_current_sealed_N148_execution_snapshot_only_not_reusable_foundation",
    },
}
EXPECTED_SECTION_SHA256 = {
    "bindings": "cb6198dbf2caa3eb7be3508a90c06d45482c3d0b4b27274493ae45f6095e5eff",
    "design_identity": "1fc41240245eda424ae89c73c78f4001bef1a4b4f9e9d6d10a35ec9e10eb59b5",
    "claim_family": "836651348a39044fe69c26ab93ecd9da8f4aace3acae0982a97ec32e767f69de",
    "fresh_synthetic_power_protocol": "188a7fd8602170c6bac232ee361977af7e51f032e65a9022d19826b7d410ae6e",
    "higher_stability_gates": "0d71016b80ad3161ede34ad5d42740cff1616ed428f785b06403357bda977e09",
    "exact_artifact_authentication": "eccd8e3c431b62bc47fb6cf9a8181b7524dab762c73f00111b94b5edc275db71",
    "canonical_schedule_registry": "257b64d84e794729ceae7e695bc0df73fe27478c0d5464632c96bbf6896a9494",
    "preserved_v10_execution_semantics": "7b9874bf18e0904fba4365a0394ac8af2e6e995b805d6a0cad7d39c30cb43fb1",
    "runtime_closure": "ef25cff2cc306812ec9e9b44da5a06377057e3fcd12244d1a0e11f096e499625",
    "unresolved_gates": "91ac9932373c2bc20f7148adc5ed986a824e5e8b442828035d4caaf34a16fe92",
    "authority": "928c2ae402c3ebaf1a45e60c9ba3409ea3c0ea7d2c06657ebba58e1ce6a517c4",
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "design_identity",
    "claim_family", "fresh_synthetic_power_protocol", "higher_stability_gates",
    "exact_artifact_authentication", "canonical_schedule_registry",
    "preserved_v10_execution_semantics", "runtime_closure", "unresolved_gates",
    "authority",
}


class StrategicTournamentV11LowDataValidationError(ValueError):
    """Raised when exact bytes or closed low-data semantics differ."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV11LowDataValidationError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_sha256(value: Any) -> str:
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
    ).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrategicTournamentV11LowDataValidationError(
                f"duplicate JSON object key: {key}"
            )
        result[key] = value
    return result


def _reject_nonfinite_token(token: str) -> None:
    raise StrategicTournamentV11LowDataValidationError(f"nonfinite JSON token: {token}")


def _finite_float(token: str) -> float:
    value = float(token)
    _require(math.isfinite(value), "JSON float conversion is nonfinite")
    return value


def strict_json_loads(raw: bytes) -> dict[str, Any]:
    try:
        document = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite_token,
            parse_float=_finite_float,
        )
    except StrategicTournamentV11LowDataValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise StrategicTournamentV11LowDataValidationError(
            "strict canonical JSON parse failed"
        ) from exc
    _require(isinstance(document, dict), "canonical v11 artifact must be an object")
    return document


def _canonical_bytes(document: Mapping[str, Any]) -> bytes:
    try:
        return (
            json.dumps(document, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
        ).encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise StrategicTournamentV11LowDataValidationError(
            "canonical JSON serialization failed"
        ) from exc


def _read_regular_nofollow(path: Path) -> bytes:
    _require(not path.is_symlink(), "canonical v11 artifact symlink rejected")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise StrategicTournamentV11LowDataValidationError(
            "canonical v11 artifact open failed"
        ) from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode), "canonical v11 artifact is not a regular file")
        _require(
            0 < metadata.st_size <= MAXIMUM_ARTIFACT_BYTES,
            "canonical v11 artifact size is outside bound",
        )
        chunks: list[bytes] = []
        consumed = 0
        while True:
            chunk = os.read(descriptor, min(65_536, MAXIMUM_ARTIFACT_BYTES + 1 - consumed))
            if not chunk:
                break
            chunks.append(chunk)
            consumed += len(chunk)
            _require(consumed <= MAXIMUM_ARTIFACT_BYTES, "canonical v11 artifact exceeds bound")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def load_canonical_preregistration(
    *, repo_root: Path = REPOSITORY_ROOT,
) -> dict[str, Any]:
    raw = _read_regular_nofollow(repo_root / PREREGISTRATION_PATH)
    _require(
        hashlib.sha256(raw).hexdigest() == CANONICAL_FILE_SHA256,
        "canonical v11 exact full-file hash mismatch",
    )
    document = strict_json_loads(raw)
    _require(_canonical_bytes(document) == raw, "canonical v11 exact-byte serialization mismatch")
    return document


def validate_bound_files(
    document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT,
) -> None:
    _require(document.get("bindings") == EXPECTED_BINDINGS, "binding registry differs")
    root = repo_root.resolve()
    for binding_id, binding in EXPECTED_BINDINGS.items():
        relative = Path(binding["path"])
        target = repo_root / relative
        resolved = target.resolve()
        _require(
            not relative.is_absolute()
            and ".." not in relative.parts
            and not target.is_symlink()
            and resolved.is_relative_to(root)
            and resolved.is_file(),
            f"unsafe or missing binding: {binding_id}",
        )
        _require(_sha256(resolved) == binding["sha256"], f"bound bytes drifted: {binding_id}")
    kernel = repo_root / KERNEL_PATH
    _require(kernel.is_file() and not kernel.is_symlink(), "v11 kernel missing or unsafe")
    _require(_sha256(kernel) == EXPECTED_KERNEL_SHA256, "v11 kernel exact bytes drifted")


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema differs")
    identity = {
        "schema_version": "11.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v11_low_data",
        "tournament_version": "v11-low-data",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "lower-data_research_only_pending_independent_review_fresh_synthetic_power_and_stability_gates",
        "purpose": "separately_preregister_an_N148_three_fold_research_design_without_replacing_or_claiming_equivalence_to_accepted_five_fold_v10",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    for section, expected in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == expected, f"section changed: {section}")

    design = document["design_identity"]
    _require(
        design["designation"] == "lower-data_research_only"
        and design["N"] == 148
        and design["outer_fold_count"] == 3
        and design["holdout_return_cell_interval"] == [112, 148],
        "low-data design identity differs",
    )
    _require(
        design["five_fold_v10_replaced"] is False
        and design["five_fold_equivalence_claimed"] is False,
        "five-fold v10 displacement or equivalence claimed",
    )
    registry = document["canonical_schedule_registry"]
    _require(registry["arbitrary_caller_schedule_permitted"] is False, "caller schedule enabled")
    _require(len(registry["entries"]) == 1, "schedule registry inventory differs")
    entry = registry["entries"][0]
    _require(
        entry["n_returns"] == 148
        and entry["fold_contract_version"] == "v4"
        and entry["schedule_sha256"] == EXPECTED_SCHEDULE_SHA256
        and _section_sha256(entry["schedule"]) == EXPECTED_SCHEDULE_SHA256,
        "N=148 immutable schedule differs",
    )
    schedule = entry["schedule"]
    _require(
        len(schedule["outer"]["folds"]) == 3
        and len(schedule["final"]["folds"]) == 2
        and schedule["outer"]["holdout_return_cell_interval"] == [112, 148],
        "three-fold schedule inventory differs",
    )
    power = document["fresh_synthetic_power_protocol"]
    _require(
        power["required_before_any_empirical_use"] is True
        and power["calibration_or_power_currently_authorized"] is False,
        "fresh power gate weakened",
    )
    stability = document["higher_stability_gates"]
    _require(
        stability["all_thresholds_jointly_required"] is True
        and stability["thresholds_passed"] is False,
        "stability gate falsely passed",
    )
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely passed")
    authority = document["authority"]
    _require(authority["synthetic_integrity_testing_authorized"] is True, "synthetic testing disabled")
    _require(
        all(
            value is False
            for key, value in authority.items()
            if key != "synthetic_integrity_testing_authorized"
        ),
        "research or operational authority opened",
    )
    closure = document["runtime_closure"]
    _require(closure["kernel_sha256"] == EXPECTED_KERNEL_SHA256, "kernel closure differs")
    _require(
        closure["runtime_semantics_manifest_sha256"] == EXPECTED_RUNTIME_SEMANTICS_SHA256,
        "runtime semantics closure differs",
    )
    from app.fund_policy.strategic_tournament_kernel_v11_low_data import (
        runtime_semantics_sha256,
    )
    _require(runtime_semantics_sha256() == EXPECTED_RUNTIME_SEMANTICS_SHA256, "runtime semantics drifted")


def validate_preregistration(
    document: Mapping[str, Any] | None = None,
    *,
    repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True,
    verify_bound_files: bool = True,
) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from canonical v11 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


def validate_schedule_artifact_for_execution(
    *, repo_root: Path = REPOSITORY_ROOT,
) -> dict[str, Any]:
    """Authenticate the exact v11 artifact before exposing its N=148 schedule."""
    return validate_preregistration(repo_root=repo_root)


__all__ = [
    "CANONICAL_FILE_SHA256",
    "EXPECTED_KERNEL_SHA256",
    "EXPECTED_RUNTIME_SEMANTICS_SHA256",
    "EXPECTED_SCHEDULE_SHA256",
    "PREREGISTRATION_PATH",
    "StrategicTournamentV11LowDataValidationError",
    "load_canonical_preregistration",
    "strict_json_loads",
    "validate_bound_files",
    "validate_preregistration",
    "validate_preregistration_semantics",
    "validate_schedule_artifact_for_execution",
]
