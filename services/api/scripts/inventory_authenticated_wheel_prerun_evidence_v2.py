"""Deterministic pre-run evidence inventory over an injected read-only adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Sequence

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import (
    ContractError,
    canonical_bytes,
    canonical_object,
    normalize_project_name,
    sha256_bytes,
)


SCHEMA_VERSION = "2.0"
ARTIFACT_DATE = "2026-08-10"
ACQUISITION_ENTRYPOINT = (
    "services/api/scripts/acquire_authenticated_fund_wheel_inventory_v1.py"
)
_PATH_META = frozenset("*?[]{}~")


class ReadOnlyInventoryAdapter(Protocol):
    def read_bytes(self, path: str) -> bytes | None:
        """Return exact bytes or None when an explicit path is absent."""


@dataclass(frozen=True)
class TargetRuntime:
    implementation: str
    python_version: str
    platform_system: str
    platform_machine: str


@dataclass(frozen=True)
class InventoryConfig:
    owner_identity: str
    owner_profile_id: str
    run_id: str
    target_runtime: TargetRuntime
    direct_roots: tuple[str, ...]
    read_roots: tuple[str, ...]
    project_paths: tuple[str, ...]
    target_runtime_candidate_paths: tuple[str, ...]
    installed_metadata_paths: tuple[str, ...]
    cache_wheel_paths: tuple[str, ...]
    existing_artifact_paths: tuple[str, ...] = ()
    authority_present: bool = False
    authority_exhausted: bool = False


@dataclass(frozen=True)
class InventoryDocuments:
    result: dict[str, Any]
    blocker_report: dict[str, Any]
    result_bytes: bytes
    blocker_report_bytes: bytes


def _text(value: Any, label: str) -> str:
    if type(value) is not str or not value or not value.isascii():
        raise ContractError(f"{label} must be non-empty ASCII")
    return value


def _path(value: Any, label: str) -> str:
    value = _text(value, label)
    if any(char in value for char in _PATH_META) or "\\" in value:
        raise ContractError(f"{label} must be an exact path without expansion")
    parts = value[1:].split("/") if value.startswith("/") else value.split("/")
    if "" in parts or "." in parts or ".." in parts:
        raise ContractError(f"{label} must be a normalized exact path")
    return value


def _paths(values: Sequence[str], label: str) -> tuple[str, ...]:
    if type(values) not in (tuple, list):
        raise ContractError(f"{label} must be an explicit path array")
    return tuple(sorted(set(_path(value, label) for value in values)))


def _under_root(path: str, roots: tuple[str, ...]) -> bool:
    return any(path == root or path.startswith(root.rstrip("/") + "/") for root in roots)


def _direct_root(value: str) -> tuple[str, str]:
    value = _text(value, "direct root")
    if value.count("==") != 1:
        raise ContractError("direct roots must be exact name==version pins")
    name, version = value.split("==")
    if not name or not version or not version.isascii():
        raise ContractError("direct root pin is invalid")
    return normalize_project_name(name), version


def _hash(value: Any, label: str) -> str:
    value = _text(value, label)
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ContractError(f"{label} must be a lowercase SHA-256")
    return value


def _observation(path: str, raw: bytes | None) -> dict[str, Any]:
    if raw is None:
        return {"path": path, "status": "MISSING"}
    if type(raw) is not bytes:
        raise ContractError("adapter must return bytes or None")
    return {
        "path": path,
        "sha256": sha256_bytes(raw),
        "size": len(raw),
        "status": "PRESENT",
    }


def _read_group(
    adapter: ReadOnlyInventoryAdapter,
    paths: tuple[str, ...],
) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    observations: list[dict[str, Any]] = []
    present: dict[str, bytes] = {}
    for path in paths:
        raw = adapter.read_bytes(path)
        observations.append(_observation(path, raw))
        if raw is not None:
            present[path] = raw
    return observations, present


def _runtime_record(path: str, raw: bytes, target: TargetRuntime) -> dict[str, Any]:
    value = canonical_object(raw)
    required = {
        "implementation", "python_version", "platform_system", "platform_machine",
        "executable_path", "executable_sha256",
    }
    if set(value) != required:
        raise ContractError("runtime candidate fields differ")
    for key in required:
        _text(value[key], f"runtime {key}")
    _hash(value["executable_sha256"], "runtime executable SHA-256")
    identity = {key: value[key] for key in sorted(required - {"executable_path"})}
    expected = {
        "implementation": target.implementation,
        "python_version": target.python_version,
        "platform_system": target.platform_system,
        "platform_machine": target.platform_machine,
    }
    actual = {key: value[key] for key in expected}
    return {
        "candidate_path": path,
        "evidence_sha256": sha256_bytes(raw),
        "identity": identity,
        "matches_target": actual == expected,
    }


def _deduplicate_runtime_candidates(
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    unique: dict[bytes, dict[str, Any]] = {}
    for record in records:
        key = canonical_bytes(record["identity"])
        current = unique.get(key)
        if current is None:
            unique[key] = {**record, "candidate_paths": [record["candidate_path"]]}
        else:
            current["candidate_paths"].append(record["candidate_path"])
    result = []
    for key in sorted(unique):
        record = unique[key]
        record["candidate_paths"].sort()
        record.pop("candidate_path")
        result.append(record)
    return result


def _metadata_record(path: str, raw: bytes, roots: set[tuple[str, str]]) -> dict[str, Any]:
    value = canonical_object(raw)
    if set(value) != {"name", "version"}:
        raise ContractError("installed metadata fields differ")
    name = normalize_project_name(_text(value["name"], "metadata name"))
    version = _text(value["version"], "metadata version")
    return {
        "path": path,
        "sha256": sha256_bytes(raw),
        "name": name,
        "version": version,
        "matches_direct_root": (name, version) in roots,
    }


def _wheel_record(path: str, raw: bytes, roots: set[tuple[str, str]]) -> dict[str, Any]:
    filename = path.rsplit("/", 1)[-1]
    if not filename.endswith(".whl"):
        raise ContractError("cache candidate is not an exact wheel path")
    stem = filename[:-4]
    parts = stem.split("-")
    if len(parts) < 5:
        raise ContractError("cache wheel filename is invalid")
    name = normalize_project_name(parts[0])
    version = parts[1]
    return {
        "path": path,
        "filename": filename,
        "sha256": sha256_bytes(raw),
        "size": len(raw),
        "matches_direct_root": (name, version) in roots,
    }


def _blocker(kind: str, detail: str, path: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"class": kind, "detail": detail}
    if path is not None:
        result["path"] = path
    return result


def inventory_prerun_evidence(
    config: InventoryConfig,
    adapter: ReadOnlyInventoryAdapter,
) -> InventoryDocuments:
    """Perform one deterministic adapter-backed inventory and return both documents."""
    if type(config.authority_present) is not bool:
        raise ContractError("authority_present must be an exact bool")
    if type(config.authority_exhausted) is not bool:
        raise ContractError("authority_exhausted must be an exact bool")
    _text(config.owner_identity, "owner identity")
    _text(config.owner_profile_id, "owner profile id")
    _text(config.run_id, "run id")
    target = config.target_runtime
    for value, label in (
        (target.implementation, "implementation"),
        (target.python_version, "python version"),
        (target.platform_system, "platform system"),
        (target.platform_machine, "platform machine"),
    ):
        _text(value, label)
    roots = _paths(config.read_roots, "read root")
    groups = {
        "project_files": _paths(config.project_paths, "project path"),
        "target_runtime_candidates": _paths(
            config.target_runtime_candidate_paths, "runtime candidate path"
        ),
        "installed_packaging_metadata": _paths(
            config.installed_metadata_paths, "installed metadata path"
        ),
        "local_wheel_candidates": _paths(config.cache_wheel_paths, "cache wheel path"),
        "existing_prerun_artifacts": _paths(
            config.existing_artifact_paths, "existing artifact path"
        ),
    }
    for paths in groups.values():
        if any(not _under_root(path, roots) for path in paths):
            raise ContractError("explicit path falls outside configured read roots")
    direct_roots = tuple(sorted(set(_direct_root(root) for root in config.direct_roots)))
    blockers: list[dict[str, Any]] = []
    observations: dict[str, Any] = {name: [] for name in groups}
    if not config.authority_present:
        blockers.append(_blocker("RUN_AUTHORITY_ABSENT", "read-only inventory authority is absent"))
    elif config.authority_exhausted:
        blockers.append(_blocker("RUN_AUTHORITY_EXHAUSTED", "read-only inventory authority is exhausted"))
    else:
        raw_groups: dict[str, dict[str, bytes]] = {}
        for name, paths in groups.items():
            observations[name], raw_groups[name] = _read_group(adapter, paths)

        project = raw_groups["project_files"]
        if (
            ACQUISITION_ENTRYPOINT not in groups["project_files"]
            or ACQUISITION_ENTRYPOINT not in project
        ):
            blockers.append(_blocker(
                "MISSING_GOVERNED_PROJECT_FILE",
                "required acquisition entrypoint is absent",
                ACQUISITION_ENTRYPOINT,
            ))

        runtime_records = [
            _runtime_record(path, raw, target)
            for path, raw in raw_groups["target_runtime_candidates"].items()
        ]
        observations["target_runtime_candidates"] = {
            "paths": observations["target_runtime_candidates"],
            "candidates": _deduplicate_runtime_candidates(runtime_records),
        }
        candidates = observations["target_runtime_candidates"]["candidates"]
        if not candidates:
            blockers.append(_blocker("TARGET_RUNTIME_ABSENT", "no target runtime evidence is present"))
        elif not any(record["matches_target"] for record in candidates):
            blockers.append(_blocker("TARGET_RUNTIME_MISMATCH", "no runtime candidate matches the target"))

        root_set = set(direct_roots)
        metadata = [
            _metadata_record(path, raw, root_set)
            for path, raw in raw_groups["installed_packaging_metadata"].items()
        ]
        observations["installed_packaging_metadata"] = {
            "paths": observations["installed_packaging_metadata"],
            "records": sorted(metadata, key=lambda item: (item["name"], item["version"], item["path"])),
        }
        if not any(record["matches_direct_root"] for record in metadata):
            blockers.append(_blocker(
                "DIRECT_ROOT_METADATA_ABSENT",
                "no matching installed direct-root metadata is present",
            ))
        wheels = [
            _wheel_record(path, raw, root_set)
            for path, raw in raw_groups["local_wheel_candidates"].items()
        ]
        observations["local_wheel_candidates"] = {
            "paths": observations["local_wheel_candidates"],
            "records": sorted(wheels, key=lambda item: (item["filename"], item["sha256"], item["path"])),
        }
        if not any(record["matches_direct_root"] for record in wheels):
            blockers.append(_blocker("DIRECT_ROOT_WHEEL_ABSENT", "no matching direct-root wheel is present"))

    blockers.sort(key=lambda item: canonical_bytes(item))
    authority_consumed = config.authority_present and not config.authority_exhausted
    blocker_report = {
        "artifact": "fund_authenticated_wheel_inventory_prerun_evidence_v2_blocker_report",
        "as_of_date": ARTIFACT_DATE,
        "schema_version": SCHEMA_VERSION,
        "owner_profile_id": config.owner_profile_id,
        "run_id": config.run_id,
        "status": "BLOCKED" if blockers else "COMPLETE",
        "blockers": blockers,
        "forbidden_actions_observed": [],
    }
    blocker_report_bytes = canonical_bytes(blocker_report)
    result = {
        "artifact": "fund_authenticated_wheel_inventory_prerun_evidence_v2_result",
        "as_of_date": ARTIFACT_DATE,
        "schema_version": SCHEMA_VERSION,
        "owner_identity": config.owner_identity,
        "owner_profile_id": config.owner_profile_id,
        "run_id": config.run_id,
        "target_runtime": {
            "implementation": target.implementation,
            "python_version": target.python_version,
            "platform_system": target.platform_system,
            "platform_machine": target.platform_machine,
        },
        "direct_roots": [f"{name}=={version}" for name, version in direct_roots],
        "read_roots": list(roots),
        "observations": observations,
        "authority": {
            "present": config.authority_present,
            "exhausted_before_invocation": config.authority_exhausted,
            "single_run_consumed": authority_consumed,
        },
        "blocker_report_sha256": sha256_bytes(blocker_report_bytes),
        "terminal_status": "BLOCKED" if blockers else "COMPLETE",
        "forbidden_actions_observed": [],
    }
    result_bytes = canonical_bytes(result)
    return InventoryDocuments(result, blocker_report, result_bytes, blocker_report_bytes)


__all__ = [
    "ACQUISITION_ENTRYPOINT",
    "InventoryConfig",
    "InventoryDocuments",
    "ReadOnlyInventoryAdapter",
    "TargetRuntime",
    "inventory_prerun_evidence",
]
