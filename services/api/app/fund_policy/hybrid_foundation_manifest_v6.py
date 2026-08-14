"""Exact hybrid foundation v6 with complete synthetic runtime hash closure."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v6-2026-08-08.json"
ARTIFACT_SHA256 = "9344fea3cc657693ddb2b97bf44de899a2a2c54a4154b7c061dc45929f599a3d"
MAX_BYTES = 2_000_000
PACKAGE_COUNT = 31
GRANT_KEY_FRAGMENTS = (
    "authoriz",
    "approv",
    "grant",
    "eligible",
    "enabled",
    "declared",
    "permit",
    "authority",
)
ALLOWED_TRUE_GRANT_KEYS = {
    "methodology_remediation_authorized",
    "static_research_anchors_declared",
    "methodology_remediation_declared",
    "synthetic_execution_authorized",
    "synthetic_fixture_compilation_authorized",
    "synthetic_fixture_execution_authorized",
    "synthetic_diagnostic_execution_authorized",
    "synthetic_lineage_adapter_execution_authorized",
    "synthetic_sealed_inference_authorized",
    "research_method_development_authorized",
    "authority_escalation_rejected_before_statistics",
    "diagnostic_rules_have_no_admission_authority",
    "all_25_declared_package_hashes_matched",
    "current_real_or_capital_authority_closed",
    "declared_25_file_hash_ledger",
}
REAL_AUTHORITY_KEYS = {
    "real_outcome_access_authorized",
    "real_prior_access_authorized",
    "real_evidence_consumption_authorized",
    "real_optimizer_execution_authorized",
    "real_joint_inference_authorized",
    "owner_consideration_authorized",
    "owner_acceptance_authorized",
    "policy_weights_approved",
    "active_overlay_approved",
    "instrument_selection_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}
REQUIRED_TRANSITIVE_RUNTIME_KEYS = {
    "legacy_lineage_artifact",
    "legacy_lineage_runtime",
    "legacy_lineage_tests",
    "legacy_joint_v2_artifact",
    "legacy_joint_v2_runtime",
    "legacy_joint_v2_tests",
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    _require(
        bool(parts)
        and not Path(relative).is_absolute()
        and all(part not in {"", ".", ".."} for part in parts),
        "unsafe v6 package path",
    )
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        descriptor = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            _require(
                stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES,
                "v6 package must be a bounded regular file",
            )
            chunks: list[bytes] = []
            remaining = MAX_BYTES + 1
            while remaining:
                chunk = os.read(descriptor, min(65_536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            _require(
                len(raw) == info.st_size and len(raw) <= MAX_BYTES,
                "v6 package changed or exceeds size bound",
            )
            return raw
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in items:
            _require(key not in value, f"duplicate JSON key: {key}")
            value[key] = item
        return value

    try:
        value = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=pairs,
            parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("strict ASCII JSON required") from exc
    _require(isinstance(value, dict), "JSON object required")
    return value


def _true_grant_keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            lowered = key.lower()
            if (
                item is True
                and not lowered.endswith("_required")
                and any(fragment in lowered for fragment in GRANT_KEY_FRAGMENTS)
            ):
                found.add(key)
            found.update(_true_grant_keys(item))
    elif isinstance(value, list):
        for item in value:
            found.update(_true_grant_keys(item))
    return found


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "v6 manifest exact artifact differs")
    payload = _strict_json(raw)
    _require(
        set(payload)
        == {
            "schema_version",
            "artifact",
            "as_of_date",
            "owner_profile_id",
            "status",
            "packages",
            "v5_P1_remediation",
            "preserved_v4_P1_remediation",
            "authority_vocabulary",
            "pre_outcome_gate",
            "post_acceptance_sequence",
        },
        "v6 manifest schema differs",
    )
    _require(
        (payload["schema_version"], payload["artifact"], payload["owner_profile_id"])
        == ("6.0", "stage4_hybrid_foundation_manifest_v6", "pilot_project_owner_personal_fund"),
        "v6 manifest identity differs",
    )
    packages = payload["packages"]
    _require(len(packages) == PACKAGE_COUNT, "v6 package count differs")
    _require(REQUIRED_TRANSITIVE_RUNTIME_KEYS <= set(packages), "transitive synthetic runtime is not closed")

    structured_packages: list[Mapping[str, Any]] = []
    for binding in packages.values():
        _require(set(binding) == {"path", "sha256"}, "v6 binding schema differs")
        package_raw = _read_beneath(repo_root, binding["path"])
        _require(hashlib.sha256(package_raw).hexdigest() == binding["sha256"], "v6 bound package differs")
        if binding["path"].endswith(".json"):
            structured_packages.append(_strict_json(package_raw))

    vocabulary = payload["authority_vocabulary"]
    _require(vocabulary["recursive_scan"] is True, "recursive authority scan disabled")
    _require(tuple(vocabulary["grant_key_fragments"]) == GRANT_KEY_FRAGMENTS, "grant vocabulary differs")
    _require(set(vocabulary["allowed_true_grant_keys"]) == ALLOWED_TRUE_GRANT_KEYS, "authority allowlist differs")
    observed: set[str] = set()
    for package in structured_packages:
        observed.update(_true_grant_keys(package))
    _require(observed <= ALLOWED_TRUE_GRANT_KEYS, "bound package opens non-synthetic authority")
    _require(vocabulary["synthetic_method_execution_authorized"] is True, "synthetic authority differs")
    _require(all(vocabulary[key] is False for key in REAL_AUTHORITY_KEYS), "real or capital authority opened")

    gate = payload["pre_outcome_gate"]
    _require(gate["independent_review_required"] is True, "independent review gate disabled")
    _require(gate["owner_acceptance_required"] is True, "owner acceptance gate disabled")
    _require(gate["real_outcomes_or_real_priors_before_both"] is False, "real evidence gate opened")
    _require(
        gate["future_real_evidence_requires_post_outcome_manifest_and_independent_review"] is True,
        "future evidence trust boundary weakened",
    )
    return {
        "valid": True,
        "bound_file_count": PACKAGE_COUNT,
        "transitive_synthetic_runtime_closed": True,
        "structured_packages_recursively_scanned": len(structured_packages),
        "synthetic_method_execution_authorized": True,
        "real_outcome_access_authorized": False,
        "owner_consideration_authorized": False,
    }


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    relative = path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    return validate_raw(_read_beneath(REPO_ROOT, relative))
