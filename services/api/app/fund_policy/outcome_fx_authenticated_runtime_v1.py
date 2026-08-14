"""Offline-only constructors and validators for the accepted FX runtime v25 design.

This module consumes synthetic or separately authenticated values supplied by a
caller.  It does not inspect the host, read artifacts, build a runtime, execute a
capability test, or open a live-run authority gate.
"""

from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import io
import json
import posixpath
import re
import zipfile
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import PurePosixPath
from typing import Any

from app.fund_policy import authenticated_wheel_inventory_acquisition_v1 as wheel_v7


OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
OWNER_IDENTITY = "contact@example.com"
RUN_ID = "stage3_outcome_FX_policy_v3_reconciliation_run_1"
DESIGN_SHA256 = "7690f9acbcf073d0f0ca2aa2078fb7418cbe0863dfed47c0d49672d07f3727e9"
DESIGN_REVIEW_SHA256 = "73f720c8194bdd05dcac0f9a690a25ea22453345498103858bcf8734be7e965d"
CONSTRUCTION_REQUEST_SHA256 = "f43dc8d2d0927b30d8af8c74619373ac94a99a9e11d393a9eff11edea9367392"
CONSTRUCTION_ACCEPTANCE_SHA256 = "2930ef4de3ed0850864b0f82214d6280283e3939cc660179c48cb4496732fd8e"
DESIGN_CHAIN = {
    18: "a16ab0de7e2cc479857c28f3b3d65bd6f0422cc1cd4b74ea4cb68b0918bcf782",
    19: "ad769ec5767f467c001e9c2cbca8222551fe7bc5b0f92c22f1f9aad27abce545",
    20: "4a3d9ecb83b7cded550be125b0812566d5cec9cbe4c0d238112313422b972106",
    21: "531797e2861a4c1d8a898010053ff588eb1ff9c71cfaff236fc9811529914780",
    22: "3236112be0d5d747c64cb6dac34c52d56e9baa7a1e4fdbaa1fa486b7dce66f0e",
    23: "8f048b79b5b6809875727a8aee0d72abb0e04b988982609d2b736e225b035e50",
    24: "c8b0d57a654bfd1cf1bec82727e8391a1984df835dc9015b3ab9f9284b21e5f7",
    25: DESIGN_SHA256,
}

ACTIVATION_PROPOSAL_SHA256: str | None = None
OWNER_RUN_ACCEPTANCE_SHA256: str | None = None
HASH_RE = re.compile(r"[0-9a-f]{64}\Z")
ASCII_RE = re.compile(r"[\x21-\x7e]+\Z")
VERSION_RE = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
LAUNCHER_RELATIVE_PATH = "services/api/scripts/launch_authenticated_FX_live_run_v25.py"
IMPLEMENTATION_RELATIVE_PATH = "services/api/app/fund_policy/outcome_fx_authenticated_runtime_v1.py"
TESTS_RELATIVE_PATH = "services/api/tests/test_outcome_fx_authenticated_runtime_v1.py"
DESIGN_PATH = "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v25-2026-08-09.json"
DESIGN_REVIEW_PATH = "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v25-independent-review-2026-08-09.json"
CONSTRUCTION_ACCEPTANCE_PATH = "docs/fund/stage3-outcome-FX-policy-v3-live-run-v25-owner-construction-acceptance-2026-08-09.json"
IMPLEMENTATION_REVIEW_PATH = "docs/fund/stage3-outcome-FX-policy-v3-live-run-v25-implementation-independent-review-2026-08-09.json"
WHEEL_INVENTORY_MANIFEST_PATH = ".artifacts/fund-wheel-inventory-v1/manifest.json"
WHEEL_INVENTORY_RESULT_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-result.json"
WHEEL_INVENTORY_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-result-independent-review-2026-08-10.json"
WHEEL_INVENTORY_ACCEPTANCE_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-result-owner-acceptance-2026-08-10.json"
WHEEL_DESIGN_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v7-2026-08-10.json"
WHEEL_DESIGN_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v7-independent-review-2026-08-10.json"
WHEEL_CONSTRUCTION_ACCEPTANCE_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-owner-construction-acceptance-2026-08-10.json"
WHEEL_IMPLEMENTATION_PATH = "services/api/app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py"
WHEEL_TESTS_PATH = "services/api/tests/test_authenticated_wheel_inventory_acquisition_v1.py"
WHEEL_IMPLEMENTATION_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-implementation-independent-review-2026-08-10.json"
WHEEL_RESOLUTION_INPUTS_PATH = "docs/fund/fund-authenticated-wheel-inventory-resolution-inputs-v1.json"
WHEEL_RUN_PROPOSAL_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-run-proposal.json"
WHEEL_OWNER_RUN_ACCEPTANCE_PATH = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-owner-run-acceptance.json"
WHEEL_DESIGN_SHA256 = wheel_v7.DESIGN_SHA256
WHEEL_DESIGN_REVIEW_SHA256 = wheel_v7.DESIGN_REVIEW_SHA256
WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256 = wheel_v7.OWNER_CONSTRUCTION_ACCEPTANCE_SHA256
WHEEL_IMPLEMENTATION_SHA256 = "57952c25e19d4f83d9be71477b942bfcee230a8391a565e2fff09c5851b0d208"
WHEEL_TESTS_SHA256 = "bbc47ccd801a97f219d980dffd9bcfbdadb70b0c73e15a3a2363ddea96f314bc"
CAPABILITY_RESULT_PATH = "docs/fund/FX-live-run-v24-Darwin-arm64-launch-capability-test-result.json"
CAPABILITY_REPORT_PATH = "docs/fund/FX-live-run-v24-Darwin-arm64-launch-capability.json"
CAPABILITY_REVIEW_PATH = "docs/fund/FX-live-run-v24-Darwin-arm64-launch-capability-independent-review.json"
EVENT_SEQUENCE = [
    "parent_validated_executable", "parent_validated_launcher", "child_started",
    "launcher_first_action", "preimport_snapshot_complete", "child_exited",
    "streams_captured",
]
PROHIBITED_IMPORT_PATHS = {
    "sitecustomize.py", "usercustomize.py", "easy-install.pth",
}
PROJECT_ROOT_MODULES = {
    "scripts.launch_authenticated_FX_live_run_v25",
    "app.fund_policy.outcome_fx_authenticated_runtime_v1",
    "app.fund_policy.outcome_fx_live_run_v1",
    "app.fund_policy.strategic_metadata_import_guard_v1",
    "app.fund_policy.authenticated_wheel_inventory_acquisition_v1",
}

DEPENDENCY_AUTHORITY = {
    "PIT_use": False, "admission": False, "allocation": False,
    "calibration": False, "database_or_private_value_query": False,
    "dependency_contract_constructed": True, "deployment": False,
    "design_and_review": False, "economic_value_use": False,
    "feature_construction": False, "implementation": False,
    "network_or_package_download": False, "orders": False,
    "reconciliation_execution": False, "runtime_build_or_install": False,
    "runtime_constructed": True, "selection": False, "trades": False,
}
CAPABILITY_AUTHORITY = {
    "capability_test_completed": True, "database_or_private_value_query": False,
    "design_and_review": False, "downstream_use": False,
    "economic_value_use": False, "implementation": False,
    "network_or_package_download": False, "reconciliation_execution": False,
    "runtime_build_or_install": False,
}
REVIEW_AUTHORITY = {
    "database_or_private_value_query": False, "downstream_use": False,
    "economic_value_use": False, "implementation": False,
    "independent_capability_review": True, "network_or_package_download": False,
    "reconciliation_execution": False, "runtime_build_or_install": False,
}
IMPLEMENTATION_REVIEW_AUTHORITY = {
    "implementation_review": True, "runtime_build_or_install": False,
    "capability_test_execution": False, "network_or_package_download": False,
    "database_or_private_value_query": False, "reconciliation_execution": False,
    "downstream_use": False,
}
ACTIVATION_AUTHORITY = {
    "one_bounded_FX_database_reconciliation_run": True,
    "network_or_provider_access": False, "PIT_use": False,
    "feature_construction": False, "calibration": False, "selection": False,
    "admission": False, "allocation": False, "deployment": False,
    "orders": False, "trades": False,
}
ACTIVATION_BINDING_KEYS = {
    "live_run_design_v3_sha256", "live_run_design_v3_review_sha256",
    "owner_construction_acceptance_sha256", "implementation_sha256",
    "tests_sha256", "dependency_contract_sha256",
    "implementation_review_sha256", "capability_test_result_sha256",
    "capability_report_sha256", "capability_review_sha256",
}
CONSTRUCTION_BINDING_KEYS = {
    "builder_path", "builder_sha256", "builder_tests_path",
    "builder_tests_sha256", "builder_review_path", "builder_review_sha256",
    "runtime_tree_manifest_sha256", "bootstrap_source_path",
    "bootstrap_source_sha256", "bootstrap_build_recipe_path",
    "bootstrap_build_recipe_sha256", "bootstrap_tests_path",
    "bootstrap_tests_sha256", "bootstrap_review_path", "bootstrap_review_sha256",
    "bootstrap_binary_sha256",
}


class FXRuntimeValidationError(ValueError):
    """A supplied offline artifact violates the accepted v25 contract."""


class FXRuntimeActivationClosed(RuntimeError):
    """No separately accepted v25 activation chain exists."""


def canonical_bytes(value: Any) -> bytes:
    try:
        return json.dumps(
            value, allow_nan=False, ensure_ascii=True, sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise FXRuntimeValidationError("canonical JSON value differs") from exc


def parse_canonical_bytes(body: bytes) -> dict[str, Any]:
    if not isinstance(body, bytes) or body.startswith(b"\xef\xbb\xbf"):
        raise FXRuntimeValidationError("canonical JSON bytes differ")
    duplicates: list[str] = []

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                duplicates.append(key)
            result[key] = value
        return result

    try:
        value = json.loads(body, object_pairs_hook=object_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FXRuntimeValidationError("canonical JSON bytes differ") from exc
    if duplicates or not isinstance(value, dict) or canonical_bytes(value) != body:
        raise FXRuntimeValidationError("canonical JSON bytes differ")
    return value


def sha256(body: bytes) -> str:
    if not isinstance(body, bytes):
        raise FXRuntimeValidationError("hash input differs")
    return hashlib.sha256(body).hexdigest()


def _exact(value: Any, keys: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != keys:
        raise FXRuntimeValidationError(f"{label} schema differs")
    return value


def _hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or HASH_RE.fullmatch(value) is None:
        raise FXRuntimeValidationError(f"{label} hash differs")
    return value


def _ascii(value: Any, label: str) -> str:
    if not isinstance(value, str) or ASCII_RE.fullmatch(value) is None:
        raise FXRuntimeValidationError(f"{label} differs")
    return value


def _integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise FXRuntimeValidationError(f"{label} differs")
    return value


def _relative(value: Any, label: str) -> str:
    value = _ascii(value, label)
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value or any(part in {"", ".", ".."} for part in path.parts):
        raise FXRuntimeValidationError(f"{label} differs")
    return value


def _absolute(value: Any, label: str) -> str:
    value = _ascii(value, label)
    if not value.startswith("/") or value.endswith("/") or posixpath.normpath(value) != value:
        raise FXRuntimeValidationError(f"{label} differs")
    return value


def _sorted_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, dict) or list(value) != sorted(value):
        raise FXRuntimeValidationError(f"{label} differs")
    return value


def _record(value: Any, label: str) -> None:
    _exact(value, {"path", "sha256"}, label)
    _relative(value["path"], f"{label} path")
    _hash(value["sha256"], label)


def validate_design_authority(blobs: Mapping[int | str, bytes]) -> None:
    expected: dict[int | str, str] = {
        **DESIGN_CHAIN, "review": DESIGN_REVIEW_SHA256,
        "request": CONSTRUCTION_REQUEST_SHA256,
        "acceptance": CONSTRUCTION_ACCEPTANCE_SHA256,
    }
    if set(blobs) != set(expected):
        raise FXRuntimeValidationError("design authority universe differs")
    for key, digest in expected.items():
        if sha256(blobs[key]) != digest:
            raise FXRuntimeValidationError("design authority binding differs")


def _validate_interpreter(value: Any) -> None:
    keys = {
        "python_implementation", "python_version", "python_executable_path",
        "python_executable_sha256", "platform_system", "platform_machine",
        "uv_version",
    }
    _exact(value, keys, "interpreter runtime")
    if value["python_implementation"] != "cpython":
        raise FXRuntimeValidationError("interpreter implementation differs")
    if VERSION_RE.fullmatch(value["python_version"]) is None:
        raise FXRuntimeValidationError("interpreter version differs")
    _absolute(value["python_executable_path"], "interpreter executable path")
    _hash(value["python_executable_sha256"], "interpreter executable")
    if value["platform_system"] != "Darwin" or value["platform_machine"] != "arm64":
        raise FXRuntimeValidationError("interpreter platform differs")
    _ascii(value["uv_version"], "uv version")


def _validate_bootstrap(value: Any) -> None:
    _exact(value, {"path", "sha256", "executable_format", "platform", "architecture"}, "bootstrap")
    _relative(value["path"], "bootstrap path")
    _hash(value["sha256"], "bootstrap")
    if (value["executable_format"], value["platform"], value["architecture"]) != ("Mach-O", "Darwin", "arm64"):
        raise FXRuntimeValidationError("bootstrap identity differs")


def _validate_launcher(value: Any) -> None:
    _exact(value, {"generation_relative_path", "sha256", "size", "mode"}, "launcher")
    if _relative(value["generation_relative_path"], "launcher path") != LAUNCHER_RELATIVE_PATH:
        raise FXRuntimeValidationError("launcher path differs")
    _hash(value["sha256"], "launcher")
    _integer(value["size"], "launcher size", minimum=1)
    if _integer(value["mode"], "launcher mode") != 0o444:
        raise FXRuntimeValidationError("launcher mode differs")


def _validate_wheel_inventory(value: Any) -> None:
    keys = {
        "design_path", "design_sha256", "design_review_path", "design_review_sha256",
        "owner_construction_acceptance_path", "owner_construction_acceptance_sha256",
        "implementation_path", "implementation_sha256", "tests_path", "tests_sha256",
        "implementation_review_path", "implementation_review_sha256",
        "resolution_inputs_path", "resolution_inputs_sha256",
        "run_proposal_path", "run_proposal_sha256",
        "owner_run_acceptance_path", "owner_run_acceptance_sha256",
        "manifest_path", "manifest_sha256", "tree_hash",
        "result_path", "result_sha256",
        "independent_review_path", "independent_review_sha256",
        "owner_acceptance_path", "owner_acceptance_sha256",
    }
    _exact(value, keys, "accepted wheel inventory")
    paths = {
        "design_path": WHEEL_DESIGN_PATH,
        "design_review_path": WHEEL_DESIGN_REVIEW_PATH,
        "owner_construction_acceptance_path": WHEEL_CONSTRUCTION_ACCEPTANCE_PATH,
        "implementation_path": WHEEL_IMPLEMENTATION_PATH,
        "tests_path": WHEEL_TESTS_PATH,
        "implementation_review_path": WHEEL_IMPLEMENTATION_REVIEW_PATH,
        "resolution_inputs_path": WHEEL_RESOLUTION_INPUTS_PATH,
        "run_proposal_path": WHEEL_RUN_PROPOSAL_PATH,
        "owner_run_acceptance_path": WHEEL_OWNER_RUN_ACCEPTANCE_PATH,
        "manifest_path": WHEEL_INVENTORY_MANIFEST_PATH,
        "result_path": WHEEL_INVENTORY_RESULT_PATH,
        "independent_review_path": WHEEL_INVENTORY_REVIEW_PATH,
        "owner_acceptance_path": WHEEL_INVENTORY_ACCEPTANCE_PATH,
    }
    for key, expected in paths.items():
        if _relative(value[key], f"wheel inventory {key}") != expected:
            raise FXRuntimeValidationError("wheel inventory cross-binding differs")
    for key, item in value.items():
        if key.endswith("_sha256") or key == "tree_hash":
            _hash(item, f"wheel inventory {key}")
    exact_hashes = {
        "design_sha256": WHEEL_DESIGN_SHA256,
        "design_review_sha256": WHEEL_DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_sha256": WHEEL_IMPLEMENTATION_SHA256,
        "tests_sha256": WHEEL_TESTS_SHA256,
    }
    if any(value[key] != expected for key, expected in exact_hashes.items()):
        raise FXRuntimeValidationError("wheel inventory v7 governance binding differs")
    if value["resolution_inputs_sha256"] == value["run_proposal_sha256"]:
        raise FXRuntimeValidationError("wheel inventory v7 resolution hash aliases run proposal")


def _validate_wheel_v7_import_export_inventory(value: Any) -> None:
    _exact(value, {"schema_version", "artifact", "modules", "tree_hash"}, "wheel v7 import export inventory")
    if (value["schema_version"], value["artifact"]) != (
        "1.0", "fund_authenticated_wheel_inventory_import_export_inventory",
    ):
        raise FXRuntimeValidationError("wheel v7 import export inventory identity differs")
    modules = value["modules"]
    if not isinstance(modules, list) or not modules:
        raise FXRuntimeValidationError("wheel v7 import export inventory modules differ")
    names = []
    keys = {
        "module", "origin_class", "source_path", "source_sha256", "is_package",
        "package_members", "defined_names", "literal_all", "dynamic_exports",
    }
    for record in modules:
        _exact(record, keys, "wheel v7 import export module")
        names.append(_ascii(record["module"], "wheel v7 inventory module"))
        if record["origin_class"] not in {"PROJECT", "EXTERNAL", "STDLIB"}:
            raise FXRuntimeValidationError("wheel v7 inventory origin class differs")
        _relative(record["source_path"], "wheel v7 inventory source path")
        _hash(record["source_sha256"], "wheel v7 inventory source")
        if type(record["is_package"]) is not bool or type(record["dynamic_exports"]) is not bool:
            raise FXRuntimeValidationError("wheel v7 inventory booleans differ")
        for field in ("package_members", "defined_names"):
            items = record[field]
            if not isinstance(items, list) or items != sorted(set(items)) or any(not isinstance(item, str) or not item for item in items):
                raise FXRuntimeValidationError("wheel v7 inventory names differ")
        literal_all = record["literal_all"]
        if literal_all is not None and (
            not isinstance(literal_all, list)
            or len(literal_all) != len(set(literal_all))
            or any(not isinstance(item, str) or not item for item in literal_all)
        ):
            raise FXRuntimeValidationError("wheel v7 inventory literal exports differ")
    if names != sorted(set(names)) or value["tree_hash"] != sha256(canonical_bytes(modules)):
        raise FXRuntimeValidationError("wheel v7 import export inventory tree differs")


def _validate_accepted_wheel_inventory_artifacts(
    dependency: Mapping[str, Any], *, manifest_bytes: bytes,
    result_bytes: bytes, review_bytes: bytes, acceptance_bytes: bytes,
    archived_files: Mapping[str, bytes], ordered_tags: Sequence[str],
    resolution_evidence: Mapping[str, Any],
) -> None:
    manifest = parse_canonical_bytes(manifest_bytes)
    result = parse_canonical_bytes(result_bytes)
    review = parse_canonical_bytes(review_bytes)
    acceptance = parse_canonical_bytes(acceptance_bytes)
    _exact(
        resolution_evidence,
        {"wheel_v7_resolution_evidence", "implementation_review_bytes"},
        "wheel v7 evidence envelope",
    )
    wheel_resolution_evidence = resolution_evidence["wheel_v7_resolution_evidence"]
    implementation_review_bytes = resolution_evidence["implementation_review_bytes"]
    implementation_review = parse_canonical_bytes(implementation_review_bytes)
    _exact(implementation_review, {
        "schema_version", "artifact", "owner_profile_id", "reviewed_design",
        "reviewed_design_review", "reviewed_owner_construction_acceptance",
        "reviewed_implementation", "reviewed_tests", "findings", "severity_counts",
        "verdict", "authority",
    }, "wheel v7 implementation review")
    if (
        implementation_review["schema_version"] != "1.0"
        or implementation_review["artifact"] != "fund_authenticated_wheel_inventory_acquisition_v7_implementation_independent_review"
        or implementation_review["owner_profile_id"] != OWNER_PROFILE_ID
    ):
        raise FXRuntimeValidationError("wheel v7 implementation review identity differs")
    review_bindings = {
        "reviewed_design": (WHEEL_DESIGN_PATH, WHEEL_DESIGN_SHA256),
        "reviewed_design_review": (WHEEL_DESIGN_REVIEW_PATH, WHEEL_DESIGN_REVIEW_SHA256),
        "reviewed_owner_construction_acceptance": (
            WHEEL_CONSTRUCTION_ACCEPTANCE_PATH, WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256,
        ),
        "reviewed_implementation": (WHEEL_IMPLEMENTATION_PATH, WHEEL_IMPLEMENTATION_SHA256),
        "reviewed_tests": (WHEEL_TESTS_PATH, WHEEL_TESTS_SHA256),
    }
    for key, (path, digest) in review_bindings.items():
        if implementation_review[key] != {"path": path, "sha256": digest}:
            raise FXRuntimeValidationError("wheel v7 implementation review binding differs")
    if (
        implementation_review["findings"] != []
        or implementation_review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or implementation_review["verdict"] != "pass"
        or implementation_review["authority"] != {
            "independent_implementation_review": True,
            "network_or_package_download": False,
            "runtime_build_or_install": False,
            "downstream_use": False,
        }
    ):
        raise FXRuntimeValidationError("wheel v7 implementation review is not clean")
    try:
        wheel_v7.validate_manifest(
            manifest, archived_files=dict(archived_files), ordered_tags=list(ordered_tags),
            resolution_evidence=wheel_resolution_evidence,
        )
        wheel_v7.validate_receipt(
            result, manifest_bytes=manifest_bytes,
            archived_files=dict(archived_files), ordered_tags=list(ordered_tags),
            resolution_evidence=wheel_resolution_evidence,
        )
    except (wheel_v7.ContractError, TypeError, ValueError) as exc:
        raise FXRuntimeValidationError("accepted wheel v7 result evidence differs") from exc
    manifest_bindings = manifest["bindings"]
    if (
        manifest_bindings["implementation_sha256"] != WHEEL_IMPLEMENTATION_SHA256
        or manifest_bindings["tests_sha256"] != WHEEL_TESTS_SHA256
        or manifest_bindings["implementation_review_sha256"] != sha256(implementation_review_bytes)
        or manifest_bindings["resolution_inputs_sha256"] == manifest_bindings["run_proposal_sha256"]
    ):
        raise FXRuntimeValidationError("accepted wheel v7 implementation or run binding differs")
    if result["terminal_status"] != "COMPLETED":
        raise FXRuntimeValidationError("accepted wheel result is not completed")
    _exact(review, {
        "schema_version", "artifact", "owner_profile_id", "reviewed_result",
        "reviewed_manifest", "inventory_tree_hash", "findings", "severity_counts",
        "verdict", "authority",
    }, "wheel inventory review")
    if (review["schema_version"], review["artifact"]) != ("1.0", "fund_authenticated_wheel_inventory_acquisition_v7_result_independent_review"):
        raise FXRuntimeValidationError("wheel inventory review identity differs")
    if review["owner_profile_id"] != OWNER_PROFILE_ID:
        raise FXRuntimeValidationError("wheel inventory review owner differs")
    if review["reviewed_result"] != {"path": WHEEL_INVENTORY_RESULT_PATH, "sha256": sha256(result_bytes)}:
        raise FXRuntimeValidationError("wheel inventory result review binding differs")
    if review["reviewed_manifest"] != {"path": WHEEL_INVENTORY_MANIFEST_PATH, "sha256": sha256(manifest_bytes)} or review["inventory_tree_hash"] != manifest["tree_hash"]:
        raise FXRuntimeValidationError("wheel inventory review binding differs")
    if review["findings"] != [] or review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0} or review["verdict"] != "pass":
        raise FXRuntimeValidationError("wheel inventory review is not clean")
    if review["authority"] != {"independent_review": True, "runtime_build_or_install": False, "downstream_use": False}:
        raise FXRuntimeValidationError("wheel inventory review authority differs")
    _exact(acceptance, {"schema_version", "artifact", "owner_profile_id", "owner_identity", "accepted_result", "accepted_review", "authorization"}, "wheel inventory acceptance")
    if (acceptance["schema_version"], acceptance["artifact"], acceptance["owner_profile_id"], acceptance["owner_identity"]) != (
        "1.0", "fund_authenticated_wheel_inventory_acquisition_v7_result_owner_acceptance", OWNER_PROFILE_ID, OWNER_IDENTITY,
    ):
        raise FXRuntimeValidationError("wheel inventory acceptance identity differs")
    if acceptance["accepted_result"] != {"path": WHEEL_INVENTORY_RESULT_PATH, "sha256": sha256(result_bytes)} or acceptance["accepted_review"] != {"path": WHEEL_INVENTORY_REVIEW_PATH, "sha256": sha256(review_bytes)}:
        raise FXRuntimeValidationError("wheel inventory acceptance binding differs")
    if acceptance["authorization"] != {"runtime_construction_input": True, "network_or_package_download": False, "downstream_use": False}:
        raise FXRuntimeValidationError("wheel inventory acceptance authority differs")
    binding = dependency["accepted_wheel_inventory"]
    inner = wheel_resolution_evidence
    wheel_dependency = inner["dependency_contract"]
    _exact(wheel_dependency, {"requirements_lock", "import_export_inventory"}, "wheel v7 dependency evidence")
    if wheel_dependency["requirements_lock"] != dependency["requirements_lock"]:
        raise FXRuntimeValidationError("wheel v7 direct root lock binding differs")
    _validate_wheel_v7_import_export_inventory(wheel_dependency["import_export_inventory"])
    if binding != {
        "design_path": WHEEL_DESIGN_PATH, "design_sha256": WHEEL_DESIGN_SHA256,
        "design_review_path": WHEEL_DESIGN_REVIEW_PATH,
        "design_review_sha256": WHEEL_DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_path": WHEEL_CONSTRUCTION_ACCEPTANCE_PATH,
        "owner_construction_acceptance_sha256": WHEEL_CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_path": WHEEL_IMPLEMENTATION_PATH,
        "implementation_sha256": WHEEL_IMPLEMENTATION_SHA256,
        "tests_path": WHEEL_TESTS_PATH, "tests_sha256": WHEEL_TESTS_SHA256,
        "implementation_review_path": WHEEL_IMPLEMENTATION_REVIEW_PATH,
        "implementation_review_sha256": sha256(implementation_review_bytes),
        "resolution_inputs_path": WHEEL_RESOLUTION_INPUTS_PATH,
        "resolution_inputs_sha256": sha256(inner["resolution_inputs_bytes"]),
        "run_proposal_path": WHEEL_RUN_PROPOSAL_PATH,
        "run_proposal_sha256": sha256(inner["run_proposal_bytes"]),
        "owner_run_acceptance_path": WHEEL_OWNER_RUN_ACCEPTANCE_PATH,
        "owner_run_acceptance_sha256": sha256(inner["owner_run_acceptance_bytes"]),
        "manifest_path": WHEEL_INVENTORY_MANIFEST_PATH,
        "manifest_sha256": sha256(manifest_bytes), "tree_hash": manifest["tree_hash"],
        "result_path": WHEEL_INVENTORY_RESULT_PATH, "result_sha256": sha256(result_bytes),
        "independent_review_path": WHEEL_INVENTORY_REVIEW_PATH,
        "independent_review_sha256": sha256(review_bytes),
        "owner_acceptance_path": WHEEL_INVENTORY_ACCEPTANCE_PATH,
        "owner_acceptance_sha256": sha256(acceptance_bytes),
    }:
        raise FXRuntimeValidationError("accepted wheel inventory binding differs")
    manifest_distributions = {
        item["normalized_name"]: item for item in manifest["distributions"]
    }
    if set(manifest_distributions) != set(dependency["installed_distributions"]):
        raise FXRuntimeValidationError("selected distribution closure differs")
    for name, distribution in dependency["installed_distributions"].items():
        selected = manifest_distributions[name]
        if (
            selected["version"] != distribution["version"]
            or selected["selected_wheel_filename"] != distribution["selected_wheel_filename"]
            or selected["selected_wheel_sha256"] != distribution["selected_wheel_sha256"]
        ):
            raise FXRuntimeValidationError("selected wheel lineage differs")
        wheel_path = f"wheels/{selected['selected_wheel_filename']}"
        raw = archived_files.get(wheel_path)
        if not isinstance(raw, bytes):
            raise FXRuntimeValidationError("selected wheel archive differs")
        record_path = f"{name.replace('-', '_')}-{distribution['version']}.dist-info/RECORD"
        try:
            with zipfile.ZipFile(io.BytesIO(raw), "r") as archive:
                names = archive.namelist()
                if names.count(record_path) != 1:
                    raise FXRuntimeValidationError("authenticated wheel RECORD identity differs")
                record_bytes = archive.read(record_path)
                archive_members = {
                    member: {"sha256": sha256(archive.read(member)), "size": archive.getinfo(member).file_size}
                    for member in names
                }
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise FXRuntimeValidationError("authenticated wheel archive differs") from exc
        if sha256(record_bytes) != distribution["wheel_RECORD_sha256"]:
            raise FXRuntimeValidationError("authenticated wheel RECORD hash differs")
        declared_members = {
            member: {"sha256": record["sha256"], "size": record["size"]}
            for member, record in distribution["wheel_members"].items()
        }
        if declared_members != archive_members:
            raise FXRuntimeValidationError("authenticated wheel member lineage differs")


def _validate_construction_bindings(value: Any) -> None:
    _exact(value, CONSTRUCTION_BINDING_KEYS, "construction bindings")
    for key, item in value.items():
        if key.endswith("_sha256"):
            _hash(item, key)
        elif key.endswith("_path"):
            _relative(item, key)
        else:
            raise FXRuntimeValidationError("construction binding differs")
    if value["bootstrap_binary_sha256"] == value["builder_sha256"]:
        raise FXRuntimeValidationError("bootstrap reviewed output differs")


def _reject_obsolete_descriptor_toolchain_evidence(value: Any) -> None:
    prohibited = ("descriptor", "fd3", "fexecve", "toolchain")
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Mapping):
            for key, item in current.items():
                folded = str(key).casefold().replace("-", "_")
                if any(token in folded for token in prohibited):
                    raise FXRuntimeValidationError(
                        "obsolete descriptor/toolchain evidence prohibited"
                    )
                pending.append(item)
        elif isinstance(current, list):
            pending.extend(current)


def _canonical_project_modules(project_files: Mapping[str, Any]) -> tuple[dict[str, str], set[str]]:
    origins: dict[str, str] = {}
    packages: set[str] = set()
    prefix = "services/api/"
    for path in project_files:
        path = _relative(path, "project path")
        if not path.startswith(prefix) or not path.endswith(".py"):
            raise FXRuntimeValidationError("project closure canonical path differs")
        relative = path[len(prefix):]
        parts = relative.split("/")
        leaf = parts[-1][:-3]
        if leaf == "__init__":
            module_parts = parts[:-1]
            packages.add(".".join(module_parts))
        else:
            module_parts = [*parts[:-1], leaf]
        if not module_parts or any(not part.isidentifier() for part in module_parts):
            raise FXRuntimeValidationError("project closure canonical path differs")
        module = ".".join(module_parts)
        if module in origins:
            raise FXRuntimeValidationError("project closure canonical module collision")
        origins[module] = path
    return dict(sorted(origins.items())), packages


def _module_prefixes(module: str) -> set[str]:
    parts = module.split(".")
    return {".".join(parts[:index]) for index in range(1, len(parts) + 1)}


def _relative_import_base(module: str, package: str, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    anchor = package.split(".") if package else []
    if node.level > len(anchor):
        raise FXRuntimeValidationError("project closure relative import differs")
    prefix = ".".join(anchor[: len(anchor) - node.level + 1])
    return ".".join(part for part in (prefix, node.module or "") if part)


def _bound_target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for item in target.elts for name in _bound_target_names(item)]
    if isinstance(target, ast.Starred):
        return _bound_target_names(target.value)
    return []


def _module_compound_has_binding_mutation(node: ast.AST) -> bool:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return True
    if isinstance(node, ast.Lambda):
        return False
    if isinstance(node, (ast.Import, ast.ImportFrom, ast.Delete, ast.NamedExpr)):
        return True
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return any(_bound_target_names(target) for target in targets)
    if isinstance(node, (ast.For, ast.AsyncFor)) and _bound_target_names(node.target):
        return True
    if isinstance(node, (ast.With, ast.AsyncWith)) and any(
        item.optional_vars is not None and _bound_target_names(item.optional_vars)
        for item in node.items
    ):
        return True
    if isinstance(node, ast.ExceptHandler) and node.name is not None:
        return True
    if isinstance(node, (ast.MatchAs, ast.MatchStar, ast.MatchMapping)) and getattr(node, "name", None):
        return True
    return any(_module_compound_has_binding_mutation(child) for child in ast.iter_child_nodes(node))


def _reject_reflection_namespace_access(
    tree: ast.AST, *, module: str, package: str,
    known_modules: set[str] | None,
) -> None:
    message = "project closure dynamic namespace/code mutation prohibited"
    prohibited_attributes = {
        "__dict__", "__builtins__", "modules", "exec", "eval", "compile",
        "__import__", "import_module", "__getattribute__", "__setattr__",
        "__delattr__",
    }
    namespace_mutators = {
        "pop", "popitem", "clear", "__delitem__", "update", "setdefault",
    }
    parents = {
        child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)
    }
    sys_aliases = {"sys"}
    module_aliases: set[str] = set()
    operator_aliases = {"operator"}

    def has_indirect_delete_target(target: ast.AST) -> bool:
        if isinstance(target, (ast.Attribute, ast.Subscript)):
            return True
        if isinstance(target, (ast.Tuple, ast.List)):
            return any(has_indirect_delete_target(item) for item in target.elts)
        if isinstance(target, ast.Starred):
            return has_indirect_delete_target(target.value)
        return False

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                module_aliases.add(bound)
                if alias.name == "sys":
                    sys_aliases.add(bound)
                if alias.name == "operator":
                    operator_aliases.add(bound)
                if alias.name == "builtins" or alias.name.startswith("builtins."):
                    raise FXRuntimeValidationError(message)
        elif isinstance(node, ast.ImportFrom):
            base = _relative_import_base(module, package, node)
            if node.module == "operator":
                factory_aliases = [
                    alias for alias in node.names
                    if alias.name in {"attrgetter", "methodcaller"}
                ]
                if factory_aliases:
                    raise FXRuntimeValidationError(message)
            if known_modules is not None:
                module_aliases.update(
                    alias.asname or alias.name for alias in node.names
                    if f"{base}.{alias.name}" in known_modules
                )
            if node.module == "builtins" or (
                isinstance(node.module, str) and node.module.startswith("builtins.")
            ):
                raise FXRuntimeValidationError(message)
            if node.module == "sys" and any(alias.name == "modules" for alias in node.names):
                raise FXRuntimeValidationError(message)

    def is_sys_modules(value: ast.AST) -> bool:
        return (
            isinstance(value, ast.Attribute)
            and value.attr == "modules"
            and isinstance(value.value, ast.Name)
            and value.value.id in sys_aliases
        )

    def is_operator_reflection_factory(value: ast.AST) -> bool:
        return (
            isinstance(value, ast.Attribute)
            and value.attr in {"attrgetter", "methodcaller"}
            and isinstance(value.value, ast.Name)
            and value.value.id in operator_aliases
        )

    if any(is_operator_reflection_factory(node) for node in ast.walk(tree)):
        raise FXRuntimeValidationError(message)

    def is_derived_alias_expression(value: ast.AST) -> bool:
        if isinstance(value, ast.Name):
            return value.id in module_aliases or value.id in {
                "builtins", "__builtins__", "globals", "locals", "vars",
            }
        if isinstance(value, ast.Attribute):
            if value.attr in {"__dict__", "__builtins__"} or is_sys_modules(value):
                return True
            return is_derived_alias_expression(value.value)
        if isinstance(value, ast.Call):
            if isinstance(value.func, ast.Name) and value.func.id in {"globals", "locals", "vars"}:
                return True
            return any(is_derived_alias_expression(argument) for argument in value.args) or any(
                is_derived_alias_expression(keyword.value) for keyword in value.keywords
            )
        return any(is_derived_alias_expression(child) for child in ast.iter_child_nodes(value))

    for node in ast.walk(tree):
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            value = node.value
        elif isinstance(node, ast.NamedExpr):
            value = node.value
        if value is not None and is_derived_alias_expression(value):
            raise FXRuntimeValidationError(message)

    def is_namespace(value: ast.AST) -> bool:
        if isinstance(value, ast.Name):
            return value.id in {"builtins", "__builtins__"}
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
            return value.func.id in {"globals", "locals", "vars"}
        if isinstance(value, ast.Attribute):
            return value.attr == "__dict__" or is_sys_modules(value)
        if isinstance(value, ast.Subscript):
            return is_namespace(value.value)
        return False

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in {
            "vars", "__dict__", "__builtins__", "builtins",
        }:
            raise FXRuntimeValidationError(message)
        if isinstance(node, ast.Attribute) and (
            node.attr in {"__dict__", "__getattribute__", "__setattr__", "__delattr__"}
            or is_sys_modules(node)
        ):
            raise FXRuntimeValidationError(message)
        if isinstance(node, ast.Delete) and node in tree.body and any(
            has_indirect_delete_target(target) for target in node.targets
        ):
            raise FXRuntimeValidationError(message)
        if not isinstance(node, ast.Call) or not isinstance(node.func, (ast.Name, ast.Attribute)):
            continue
        selector = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
        if selector in {"getattr", "hasattr", "setattr", "delattr"}:
            attribute = node.args[1] if len(node.args) >= 2 else None
            static_name = attribute.value if isinstance(attribute, ast.Constant) else None
            root = node.args[0] if node.args else None
            if (
                not isinstance(static_name, str)
                or static_name in prohibited_attributes
                or root is not None and (
                    is_namespace(root)
                    or isinstance(root, ast.Name) and root.id in module_aliases
                )
            ):
                raise FXRuntimeValidationError(message)
        if isinstance(node.func, ast.Attribute) and node.func.attr in namespace_mutators:
            if is_namespace(node.func.value):
                raise FXRuntimeValidationError(message)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Name) or node.id not in {"getattr", "hasattr"}:
            continue
        parent = parents.get(node)
        if not isinstance(parent, ast.Call) or parent.func is not node:
            raise FXRuntimeValidationError(message)


def _reject_dynamic_namespace_or_code_mutation(tree: ast.AST) -> None:
    prohibited = {
        "exec", "eval", "globals", "locals", "setattr", "delattr",
        "compile", "__import__", "import_module", "importlib",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in prohibited:
            raise FXRuntimeValidationError(
                "project closure dynamic namespace/code mutation prohibited"
            )
        if isinstance(node, ast.Attribute) and node.attr in prohibited:
            raise FXRuntimeValidationError(
                "project closure dynamic namespace/code mutation prohibited"
            )
        if isinstance(node, ast.alias) and (
            node.name.rsplit(".", 1)[-1] in prohibited
            or node.name == "importlib"
            or node.name.startswith("importlib.")
            or node.asname in prohibited
        ):
            raise FXRuntimeValidationError(
                "project closure dynamic namespace/code mutation prohibited"
            )
        if isinstance(node, ast.ImportFrom) and (
            node.module == "importlib"
            or isinstance(node.module, str) and node.module.startswith("importlib.")
        ):
            raise FXRuntimeValidationError(
                "project closure dynamic namespace/code mutation prohibited"
            )
        if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
            selector = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            if selector == "getattr" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                if node.args[1].value in prohibited:
                    raise FXRuntimeValidationError(
                        "project closure dynamic namespace/code mutation prohibited"
                    )
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            if node.slice.value in prohibited and isinstance(node.value, ast.Attribute):
                if node.value.attr == "__dict__":
                    raise FXRuntimeValidationError(
                        "project closure dynamic namespace/code mutation prohibited"
                    )


def _parse_project_module(
    module: str, body: bytes, *, is_package: bool,
    known_modules: set[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(body, bytes):
        raise FXRuntimeValidationError("project closure source bytes differ")
    try:
        tree = ast.parse(body.decode("utf-8"), filename=module)
    except (UnicodeDecodeError, SyntaxError) as exc:
        raise FXRuntimeValidationError("project closure source syntax differs") from exc
    binding_histories: dict[str, list[dict[str, Any]]] = {}
    declared_exports: list[str] | None = None
    package = module if is_package else module.rpartition(".")[0]

    compound_types = (
        ast.If, ast.Try, ast.TryStar, ast.For, ast.AsyncFor, ast.While,
        ast.With, ast.AsyncWith, ast.Match,
    )
    if any(
        isinstance(node, compound_types) and _module_compound_has_binding_mutation(node)
        for node in tree.body
    ):
        raise FXRuntimeValidationError(
            "project closure module compound binding mutation prohibited"
        )
    _reject_reflection_namespace_access(
        tree, module=module, package=package, known_modules=known_modules,
    )
    _reject_dynamic_namespace_or_code_mutation(tree)

    def record_binding(
        name: str, *, kind: str, node: ast.AST,
        target_base: str | None = None, target_name: str | None = None,
    ) -> None:
        binding_histories.setdefault(name, []).append({
            "kind": kind, "position": (node.lineno, node.col_offset),
            "target_base": target_base, "target_name": target_name,
        })

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == "__getattr__":
                raise FXRuntimeValidationError("project closure dynamic import/export differs")
            record_binding(node.name, kind="definition", node=node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [name for target in targets for name in _bound_target_names(target)]
            if "__all__" in names:
                literal = node.value
                if not isinstance(literal, (ast.List, ast.Tuple)) or any(
                    not isinstance(item, ast.Constant) or not isinstance(item.value, str)
                    for item in literal.elts
                ):
                    raise FXRuntimeValidationError("project closure dynamic import/export differs")
                declared_exports = [item.value for item in literal.elts]
            if not isinstance(node, ast.AnnAssign) or node.value is not None:
                for name in names:
                    if name != "__all__":
                        record_binding(name, kind="definition", node=node)
        elif isinstance(node, ast.AugAssign):
            for name in _bound_target_names(node.target):
                record_binding(name, kind="rebind", node=node)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                for name in _bound_target_names(target):
                    record_binding(name, kind="delete", node=node)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                target = alias.name if alias.asname else alias.name.split(".")[0]
                record_binding(
                    bound, kind="import", node=node,
                    target_base=target,
                )
        elif isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                raise FXRuntimeValidationError("project closure dynamic import/export differs")
            base = _relative_import_base(module, package, node)
            for alias in node.names:
                record_binding(
                    alias.asname or alias.name, kind="import_from",
                    node=node, target_base=base, target_name=alias.name,
                )
    for history in binding_histories.values():
        history.sort(key=lambda binding: binding["position"])
    return {
        "tree": tree, "binding_histories": binding_histories,
        "declared_exports": declared_exports,
    }


def _require_local_module(
    module: str, *, known: set[str], packages: set[str], local_roots: set[str],
) -> set[str]:
    if not module or module.split(".", 1)[0] not in local_roots:
        return set()
    if module not in known:
        raise FXRuntimeValidationError("project closure imported module missing")
    prefixes = _module_prefixes(module)
    if not prefixes <= known or any(prefix != module and prefix not in packages for prefix in prefixes):
        raise FXRuntimeValidationError("project closure parent package missing")
    return prefixes


def _resolve_project_binding(
    base: str, name: str, *, before_position: tuple[int, int] | None,
    known: set[str],
    packages: set[str], parsed: Mapping[str, Mapping[str, Any]],
    local_roots: set[str], resolving: set[tuple[str, str]],
) -> set[str]:
    imported = _require_local_module(
        base, known=known, packages=packages, local_roots=local_roots,
    )
    if not imported:
        return set()
    child = f"{base}.{name}"
    if child in known:
        imported.update(_require_local_module(
            child, known=known, packages=packages, local_roots=local_roots,
        ))
        return imported
    history = parsed[base]["binding_histories"].get(name, [])
    state: Mapping[str, Any] | None = None
    for binding in history:
        if before_position is not None and binding["position"] >= before_position:
            break
        if binding["kind"] == "delete":
            state = None
        elif binding["kind"] == "rebind":
            if state is not None:
                state = binding
        else:
            state = binding
    identity = (base, name)
    if state is None or identity in resolving:
        raise FXRuntimeValidationError(
            "project closure authenticated child missing at import statement"
        )
    binding = state
    if binding["kind"] == "definition":
        return imported
    target_base = binding["target_base"]
    target_name = binding["target_name"]
    import_position = binding["position"]
    resolving.add(identity)
    try:
        if target_name is None:
            imported.update(_require_local_module(
                target_base, known=known, packages=packages, local_roots=local_roots,
            ))
        else:
            imported.update(_resolve_project_binding(
                target_base, target_name,
                before_position=import_position if target_base == base else None,
                known=known, packages=packages, parsed=parsed,
                local_roots=local_roots, resolving=resolving,
            ))
    finally:
        resolving.remove(identity)
    return imported


def _project_imports(
    module: str, tree: ast.Module, *, known: set[str], packages: set[str],
    parsed: Mapping[str, Mapping[str, Any]], local_roots: set[str],
) -> set[str]:
    imported: set[str] = set()
    package = module if module in packages else module.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.update(_require_local_module(
                    alias.name, known=known, packages=packages, local_roots=local_roots,
                ))
        elif isinstance(node, ast.ImportFrom):
            base = _relative_import_base(module, package, node)
            if not base or base.split(".", 1)[0] not in local_roots:
                continue
            imported.update(_require_local_module(
                base, known=known, packages=packages, local_roots=local_roots,
            ))
            for alias in node.names:
                if alias.name == "*":
                    raise FXRuntimeValidationError("project closure dynamic import/export differs")
                imported.update(_resolve_project_binding(
                    base, alias.name,
                    before_position=(node.lineno, node.col_offset) if base == module else None,
                    known=known, packages=packages, parsed=parsed,
                    local_roots=local_roots, resolving=set(),
                ))
    return imported


def validate_project_module_closure(
    project_files: Mapping[str, Any], *, source_bytes: Mapping[str, bytes],
) -> dict[str, str]:
    project = _sorted_mapping(project_files, "project files")
    sources = _sorted_mapping(source_bytes, "project closure sources")
    origins, packages = _canonical_project_modules(project)
    if set(sources) != set(project):
        raise FXRuntimeValidationError("project closure source universe differs")
    expected_files = dict(sorted((path, sha256(sources[path])) for path in sources))
    if dict(project) != expected_files:
        raise FXRuntimeValidationError("project closure project_files differs")
    known = set(origins)
    if not PROJECT_ROOT_MODULES <= known:
        raise FXRuntimeValidationError("project closure root missing")
    parsed = {
        module: _parse_project_module(
            module, sources[path], is_package=module in packages,
            known_modules=known,
        )
        for module, path in origins.items()
    }
    local_roots = {module.split(".", 1)[0] for module in known}
    for module, record in parsed.items():
        declared = record["declared_exports"]
        if declared is None:
            continue
        if len(declared) != len(set(declared)):
            raise FXRuntimeValidationError("project closure declared exports differ")
        for name in declared:
            if not name or not name.isidentifier():
                raise FXRuntimeValidationError("project closure declared exports differ")
            _resolve_project_binding(
                module, name, before_position=None, known=known, packages=packages,
                parsed=parsed, local_roots=local_roots, resolving=set(),
            )
    reachable = set()
    for root in PROJECT_ROOT_MODULES:
        reachable.update(_require_local_module(
            root, known=known, packages=packages, local_roots=local_roots,
        ))
    pending = list(sorted(reachable))
    visited: set[str] = set()
    while pending:
        module = pending.pop()
        if module in visited:
            continue
        visited.add(module)
        imported = _project_imports(
            module, parsed[module]["tree"], known=known, packages=packages,
            parsed=parsed, local_roots=local_roots,
        )
        for target in imported - reachable:
            reachable.add(target)
            pending.append(target)
    if known != reachable:
        raise FXRuntimeValidationError("project closure module universe differs")
    return expected_files


def _validate_distribution(name: str, value: Any) -> dict[str, dict[str, Any]]:
    keys = {
        "normalized_name", "version", "selected_wheel_filename",
        "selected_wheel_sha256", "wheel_tags", "wheel_RECORD_sha256",
        "wheel_members", "installation_generated_files", "import_origins",
    }
    _exact(value, keys, "installed distribution")
    if name != name.lower().replace("_", "-") or value["normalized_name"] != name:
        raise FXRuntimeValidationError("installed distribution name differs")
    _ascii(value["version"], "distribution version")
    filename = _ascii(value["selected_wheel_filename"], "wheel filename")
    if "/" in filename or "\\" in filename or ".." in filename or not filename.endswith(".whl"):
        raise FXRuntimeValidationError("wheel filename differs")
    identity = f"{name.replace('-', '_')}-{value['version']}"
    if not filename.startswith(f"{identity}-"):
        raise FXRuntimeValidationError("wheel distribution identity differs")
    _hash(value["selected_wheel_sha256"], "selected wheel")
    _hash(value["wheel_RECORD_sha256"], "wheel RECORD")
    tags = value["wheel_tags"]
    if not isinstance(tags, list) or tags != sorted(set(tags)) or not tags:
        raise FXRuntimeValidationError("wheel tags differ")
    members = _sorted_mapping(value["wheel_members"], "wheel members")
    generated = _sorted_mapping(value["installation_generated_files"], "generated files")
    installed: dict[str, dict[str, Any]] = {}
    dist_info = f"{identity}.dist-info"
    data_root = f"{identity}.data"
    required_metadata = {f"{dist_info}/METADATA", f"{dist_info}/WHEEL", f"{dist_info}/RECORD"}
    if not required_metadata <= set(members):
        raise FXRuntimeValidationError("wheel canonical metadata differs")
    for archive_path, record in members.items():
        _relative(archive_path, "wheel member path")
        if ".dist-info/" in archive_path and archive_path.split("/", 1)[0] != dist_info:
            raise FXRuntimeValidationError("wheel dist-info identity differs")
        _exact(record, {"sha256", "size", "installed_path"}, "wheel member")
        _hash(record["sha256"], "wheel member")
        _integer(record["size"], "wheel member size")
        installed_path = _relative(record["installed_path"], "wheel installed path")
        first, separator, remainder = archive_path.partition("/")
        if first.endswith(".data"):
            if first != data_root or not separator:
                raise FXRuntimeValidationError("wheel data identity differs")
            scheme, separator, relative = remainder.partition("/")
            if scheme not in {"purelib", "platlib"} or not separator or installed_path != relative:
                raise FXRuntimeValidationError("wheel data mapping differs")
        elif installed_path != archive_path:
            raise FXRuntimeValidationError("wheel installation mapping differs")
        if installed_path in installed:
            raise FXRuntimeValidationError("installed path collision differs")
        installed[installed_path] = {
            "sha256": record["sha256"], "size": record["size"], "mode": 0o444,
            "generation_rule": None,
        }
    for path, record in generated.items():
        installed_path = _relative(path, "generated path")
        if not isinstance(record, Mapping):
            raise FXRuntimeValidationError("generated file schema differs")
        rule = record.get("generation_rule")
        keys = {"sha256", "size", "mode", "generation_rule"}
        if rule == "literal_base64url":
            keys.add("literal_base64url")
        _exact(record, keys, "generated file")
        _hash(record["sha256"], "generated file")
        _integer(record["size"], "generated file size")
        if _integer(record["mode"], "generated file mode") != 0o444:
            raise FXRuntimeValidationError("generated file mode differs")
        if rule not in {"empty_file", "literal_base64url"}:
            raise FXRuntimeValidationError("generated rule differs")
        if rule == "empty_file":
            generated_bytes = b""
        else:
            literal = record["literal_base64url"]
            if not isinstance(literal, str) or not literal.isascii() or "=" in literal or re.fullmatch(r"[A-Za-z0-9_-]*", literal) is None:
                raise FXRuntimeValidationError("generated literal base64url differs")
            try:
                generated_bytes = base64.b64decode(
                    literal + "=" * (-len(literal) % 4), altchars=b"-_", validate=True,
                )
            except (binascii.Error, ValueError) as exc:
                raise FXRuntimeValidationError("generated literal base64url differs") from exc
            canonical = base64.urlsafe_b64encode(generated_bytes).decode("ascii").rstrip("=")
            if canonical != literal:
                raise FXRuntimeValidationError("generated literal base64url is noncanonical")
        if record["size"] != len(generated_bytes) or record["sha256"] != sha256(generated_bytes):
            raise FXRuntimeValidationError("generated file derivation differs")
        if installed_path in installed:
            raise FXRuntimeValidationError("installed path collision differs")
        installed[installed_path] = {
            "sha256": record["sha256"], "size": record["size"],
            "mode": record["mode"], "generation_rule": record["generation_rule"],
        }
    origins = _sorted_mapping(value["import_origins"], "import origins")
    if not origins:
        raise FXRuntimeValidationError("import origins empty")
    for module, path in origins.items():
        _ascii(module, "import module")
        if _relative(path, "import origin") not in installed:
            raise FXRuntimeValidationError("import origin differs")
    return installed


def _runtime_policy_sha256(value: Mapping[str, Any]) -> str:
    candidate = deepcopy(dict(value))
    guard = candidate.get("import_guard")
    if not isinstance(guard, dict) or "policy_sha256" not in guard:
        raise FXRuntimeValidationError("import guard policy schema differs")
    guard["policy_sha256"] = "0" * 64
    return sha256(canonical_bytes(candidate))


def _validate_runtime_authentication(
    value: Any, distributions: Mapping[str, Any],
    paths: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> None:
    keys = {
        "site_packages_root", "site_packages_directories", "site_packages_files",
        "stdlib_files", "builtin_modules", "frozen_modules", "import_guard",
    }
    _exact(value, keys, "runtime authentication")
    root = _relative(value["site_packages_root"], "site-packages root")
    directories = _sorted_mapping(value["site_packages_directories"], "site-packages directories")
    for path, record in directories.items():
        _relative(path, "site-packages directory")
        _exact(record, {"mode"}, "site-packages directory")
        if _integer(record["mode"], "site-packages directory mode") != 0o555:
            raise FXRuntimeValidationError("writable runtime directory")
    files = _sorted_mapping(value["site_packages_files"], "site-packages files")
    expected = {(name, path): lineage for name, items in paths.items() for path, lineage in items.items()}
    observed: dict[tuple[str, str], dict[str, Any]] = {}
    for path, record in files.items():
        _relative(path, "site-packages file")
        if path.endswith((".pyc", ".pyo", ".pth")) or PurePosixPath(path).name in PROHIBITED_IMPORT_PATHS or "__pycache__" in path.split("/"):
            raise FXRuntimeValidationError("prohibited runtime file")
        _exact(record, {"sha256", "size", "mode", "distribution"}, "site-packages file")
        _hash(record["sha256"], "site-packages file")
        _integer(record["size"], "site-packages file size")
        if _integer(record["mode"], "site-packages file mode") != 0o444 or record["distribution"] not in distributions:
            raise FXRuntimeValidationError("site-packages file identity differs")
        observed[(record["distribution"], path)] = {
            "sha256": record["sha256"], "size": record["size"], "mode": record["mode"],
            "generation_rule": expected.get((record["distribution"], path), {}).get("generation_rule"),
        }
    if observed != expected:
        raise FXRuntimeValidationError("site-packages installed-file lineage differs")
    expected_directories = set()
    for path in files:
        parent = PurePosixPath(path).parent
        while str(parent) != ".":
            expected_directories.add(str(parent))
            parent = parent.parent
    if set(directories) != expected_directories:
        raise FXRuntimeValidationError("site-packages directory universe differs")
    stdlib = _sorted_mapping(value["stdlib_files"], "stdlib files")
    for module, record in stdlib.items():
        _ascii(module, "stdlib module")
        _exact(record, {"normalized_absolute_path", "sha256", "size", "mode"}, "stdlib file")
        _absolute(record["normalized_absolute_path"], "stdlib path")
        _hash(record["sha256"], "stdlib file")
        _integer(record["size"], "stdlib size")
        if _integer(record["mode"], "stdlib mode") & 0o022:
            raise FXRuntimeValidationError("writable stdlib file")
    builtin = value["builtin_modules"]
    frozen = value["frozen_modules"]
    for label, names in (("builtin", builtin), ("frozen", frozen)):
        if not isinstance(names, list) or names != sorted(set(names)) or any(not isinstance(item, str) or not item for item in names):
            raise FXRuntimeValidationError(f"{label} modules differ")
    if set(builtin) & set(frozen):
        raise FXRuntimeValidationError("builtin frozen overlap")
    module_owners: dict[str, str] = {}
    module_sets = {
        "stdlib": set(stdlib), "builtin": set(builtin), "frozen": set(frozen),
    }
    for distribution_name, distribution in distributions.items():
        module_sets[f"distribution:{distribution_name}"] = set(distribution["import_origins"])
    for owner, names in module_sets.items():
        for name in names:
            if name in module_owners:
                raise FXRuntimeValidationError("shadow module ownership differs")
            module_owners[name] = owner
    guard = value["import_guard"]
    _exact(guard, {"implementation_path", "implementation_sha256", "policy_sha256"}, "import guard")
    _relative(guard["implementation_path"], "import guard path")
    _hash(guard["implementation_sha256"], "import guard implementation")
    _hash(guard["policy_sha256"], "import guard policy")
    if guard["policy_sha256"] != _runtime_policy_sha256(value):
        raise FXRuntimeValidationError("import guard policy hash differs")
    if root in files:
        raise FXRuntimeValidationError("site-packages root collision")


def _validate_dependency_contract(
    value: Mapping[str, Any], *, runtime_manifest_bytes: bytes | None = None,
    project_source_bytes: Mapping[str, bytes] | None = None,
    wheel_inventory_manifest_bytes: bytes | None = None,
    wheel_inventory_result_bytes: bytes | None = None,
    wheel_inventory_review_bytes: bytes | None = None,
    wheel_inventory_acceptance_bytes: bytes | None = None,
    wheel_inventory_archived_files: Mapping[str, bytes] | None = None,
    wheel_inventory_ordered_tags: Sequence[str] | None = None,
    wheel_inventory_resolution_evidence: Mapping[str, Any] | None = None,
    _allow_synthetic_fixture: bool = False,
    _skip_external_evidence: bool = False,
) -> dict[str, Any]:
    _reject_obsolete_descriptor_toolchain_evidence(value)
    keys = {
        "schema_version", "artifact", "entrypoint", "bootstrap", "launcher",
        "project_files", "requirements_lock", "accepted_wheel_inventory",
        "interpreter_runtime", "installed_distributions", "runtime_authentication",
        "dynamic_entrypoints", "construction_bindings", "authority",
    }
    _exact(value, keys, "dependency contract")
    production_artifact = "stage3_outcome_FX_policy_v3_live_run_dependency_contract"
    synthetic_artifact = "stage3_outcome_FX_policy_v3_live_run_dependency_contract_synthetic_fixture"
    expected_artifact = synthetic_artifact if _allow_synthetic_fixture else production_artifact
    if (value["schema_version"], value["artifact"], value["entrypoint"], value["dynamic_entrypoints"]) != (
        "2.0", expected_artifact, "app.fund_policy.outcome_fx_live_run_v1.execute_authorized_run", [],
    ):
        raise FXRuntimeValidationError("dependency contract identity differs")
    _validate_bootstrap(value["bootstrap"])
    _validate_launcher(value["launcher"])
    project = _sorted_mapping(value["project_files"], "project files")
    for path, digest in project.items():
        _relative(path, "project path")
        _hash(digest, "project file")
    if project_source_bytes is None:
        raise FXRuntimeValidationError("project closure evidence missing")
    validate_project_module_closure(project, source_bytes=project_source_bytes)
    _exact(
        value["requirements_lock"],
        {"path", "sha256", "direct_roots", "distributions"},
        "requirements lock",
    )
    _relative(value["requirements_lock"]["path"], "requirements lock path")
    _hash(value["requirements_lock"]["sha256"], "requirements lock")
    roots = value["requirements_lock"]["direct_roots"]
    distributions_lock = value["requirements_lock"]["distributions"]
    if not isinstance(roots, list) or not roots or roots != sorted(set(roots)):
        raise FXRuntimeValidationError("requirements lock direct roots differ")
    if not isinstance(distributions_lock, dict) or list(distributions_lock) != sorted(distributions_lock):
        raise FXRuntimeValidationError("requirements lock distributions differ")
    for name, record in distributions_lock.items():
        _ascii(name, "requirements lock distribution")
        _exact(
            record,
            {"version", "selected_wheel_filename", "selected_wheel_sha256"},
            "requirements lock distribution",
        )
        _ascii(record["version"], "requirements lock version")
        _ascii(record["selected_wheel_filename"], "requirements lock wheel")
        _hash(record["selected_wheel_sha256"], "requirements lock wheel")
    _validate_wheel_inventory(value["accepted_wheel_inventory"])
    _validate_interpreter(value["interpreter_runtime"])
    distributions = _sorted_mapping(value["installed_distributions"], "installed distributions")
    if not distributions:
        raise FXRuntimeValidationError("installed distributions empty")
    paths = {name: _validate_distribution(name, record) for name, record in distributions.items()}
    _validate_runtime_authentication(value["runtime_authentication"], distributions, paths)
    guard = value["runtime_authentication"]["import_guard"]
    if project.get(guard["implementation_path"]) != guard["implementation_sha256"]:
        raise FXRuntimeValidationError("import guard project binding differs")
    _validate_construction_bindings(value["construction_bindings"])
    if value["construction_bindings"]["bootstrap_binary_sha256"] != value["bootstrap"]["sha256"]:
        raise FXRuntimeValidationError("bootstrap binary review binding differs")
    if value["launcher"]["sha256"] != project[LAUNCHER_RELATIVE_PATH]:
        raise FXRuntimeValidationError("launcher project hash differs")
    if value["authority"] != DEPENDENCY_AUTHORITY:
        raise FXRuntimeValidationError("dependency authority differs")
    forbidden = {key for key in value if "capability" in key.casefold()}
    forbidden.update(key for key in value["construction_bindings"] if "capability" in key.casefold())
    if forbidden:
        raise FXRuntimeValidationError("dependency contract contains future capability binding")
    evidence = (
        runtime_manifest_bytes, wheel_inventory_manifest_bytes,
        project_source_bytes,
        wheel_inventory_result_bytes, wheel_inventory_review_bytes,
        wheel_inventory_acceptance_bytes, wheel_inventory_archived_files,
        wheel_inventory_ordered_tags,
        wheel_inventory_resolution_evidence,
    )
    if value["authority"]["runtime_constructed"] and not (_allow_synthetic_fixture or _skip_external_evidence) and any(item is None for item in evidence):
        raise FXRuntimeValidationError("constructed runtime evidence is incomplete")
    if runtime_manifest_bytes is not None:
        manifest = parse_canonical_bytes(runtime_manifest_bytes)
        validate_runtime_tree_manifest(manifest, value)
        if sha256(runtime_manifest_bytes) != value["construction_bindings"]["runtime_tree_manifest_sha256"]:
            raise FXRuntimeValidationError("runtime tree manifest binding differs")
    inventory_values = (
        wheel_inventory_manifest_bytes, wheel_inventory_result_bytes,
        wheel_inventory_review_bytes, wheel_inventory_acceptance_bytes,
        wheel_inventory_archived_files, wheel_inventory_ordered_tags,
        wheel_inventory_resolution_evidence,
    )
    if any(item is not None for item in inventory_values):
        if any(item is None for item in inventory_values):
            raise FXRuntimeValidationError("wheel inventory evidence incomplete")
        _validate_accepted_wheel_inventory_artifacts(
            value, manifest_bytes=wheel_inventory_manifest_bytes,
            result_bytes=wheel_inventory_result_bytes,
            review_bytes=wheel_inventory_review_bytes,
            acceptance_bytes=wheel_inventory_acceptance_bytes,
            archived_files=wheel_inventory_archived_files,
            ordered_tags=wheel_inventory_ordered_tags,
            resolution_evidence=wheel_inventory_resolution_evidence,
        )
    return deepcopy(dict(value))


def validate_dependency_contract(
    value: Mapping[str, Any], *, runtime_manifest_bytes: bytes,
    project_source_bytes: Mapping[str, bytes],
    wheel_inventory_manifest_bytes: bytes, wheel_inventory_result_bytes: bytes,
    wheel_inventory_review_bytes: bytes, wheel_inventory_acceptance_bytes: bytes,
    wheel_inventory_archived_files: Mapping[str, bytes],
    wheel_inventory_ordered_tags: Sequence[str],
    wheel_inventory_resolution_evidence: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate a production contract only with its complete authenticated evidence."""

    return _validate_dependency_contract(
        value, runtime_manifest_bytes=runtime_manifest_bytes,
        project_source_bytes=project_source_bytes,
        wheel_inventory_manifest_bytes=wheel_inventory_manifest_bytes,
        wheel_inventory_result_bytes=wheel_inventory_result_bytes,
        wheel_inventory_review_bytes=wheel_inventory_review_bytes,
        wheel_inventory_acceptance_bytes=wheel_inventory_acceptance_bytes,
        wheel_inventory_archived_files=wheel_inventory_archived_files,
        wheel_inventory_ordered_tags=wheel_inventory_ordered_tags,
        wheel_inventory_resolution_evidence=wheel_inventory_resolution_evidence,
    )


def _validate_synthetic_dependency_fixture(
    value: Mapping[str, Any], *, project_source_bytes: Mapping[str, bytes],
) -> dict[str, Any]:
    return _validate_dependency_contract(
        value, project_source_bytes=project_source_bytes,
        _allow_synthetic_fixture=True,
    )


def build_dependency_contract(
    *, runtime_manifest_bytes: bytes, wheel_inventory_manifest_bytes: bytes,
    project_source_bytes: Mapping[str, bytes],
    wheel_inventory_result_bytes: bytes, wheel_inventory_review_bytes: bytes,
    wheel_inventory_acceptance_bytes: bytes,
    wheel_inventory_archived_files: Mapping[str, bytes],
    wheel_inventory_resolution_evidence: Mapping[str, Any],
    wheel_inventory_ordered_tags: Sequence[str], **fields: Any,
) -> dict[str, Any]:
    value = {
        "schema_version": "2.0",
        "artifact": "stage3_outcome_FX_policy_v3_live_run_dependency_contract",
        "entrypoint": "app.fund_policy.outcome_fx_live_run_v1.execute_authorized_run",
        "dynamic_entrypoints": [],
        **fields,
    }
    return validate_dependency_contract(
        value, runtime_manifest_bytes=runtime_manifest_bytes,
        project_source_bytes=project_source_bytes,
        wheel_inventory_manifest_bytes=wheel_inventory_manifest_bytes,
        wheel_inventory_result_bytes=wheel_inventory_result_bytes,
        wheel_inventory_review_bytes=wheel_inventory_review_bytes,
        wheel_inventory_acceptance_bytes=wheel_inventory_acceptance_bytes,
        wheel_inventory_archived_files=wheel_inventory_archived_files,
        wheel_inventory_ordered_tags=wheel_inventory_ordered_tags,
        wheel_inventory_resolution_evidence=wheel_inventory_resolution_evidence,
    )


def build_runtime_tree_manifest(nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    value = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_authenticated_runtime_tree_manifest",
        "runtime_root": ".runtime/fund/fx-live-run-v25",
        "nodes": [dict(node) for node in nodes],
        "authority": {
            "runtime_manifest_constructed": True, "runtime_build_or_install": False,
            "network_or_package_download": False, "database_or_private_value_query": False,
            "reconciliation_execution": False, "downstream_use": False,
        },
    }
    validate_runtime_tree_manifest(value)
    return value


def validate_runtime_tree_manifest(value: Mapping[str, Any], dependency: Mapping[str, Any] | None = None) -> dict[str, Any]:
    _exact(value, {"schema_version", "artifact", "runtime_root", "nodes", "authority"}, "runtime tree manifest")
    if (value["schema_version"], value["artifact"], value["runtime_root"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_authenticated_runtime_tree_manifest",
        ".runtime/fund/fx-live-run-v25",
    ):
        raise FXRuntimeValidationError("runtime tree manifest identity differs")
    nodes = value["nodes"]
    if not isinstance(nodes, list) or not nodes or [item.get("path") for item in nodes if isinstance(item, Mapping)] != sorted(item.get("path") for item in nodes if isinstance(item, Mapping)):
        raise FXRuntimeValidationError("runtime tree node order differs")
    paths: set[str] = set()
    file_hashes: dict[str, str] = {}
    directory_paths: set[str] = set()
    for node in nodes:
        _exact(node, {"path", "node_type", "mode", "size", "sha256"}, "runtime tree node")
        path = _relative(node["path"], "runtime tree path")
        if path in paths:
            raise FXRuntimeValidationError("runtime tree duplicate path")
        paths.add(path)
        if node["node_type"] == "DIRECTORY":
            if node["mode"] != 0o555 or node["size"] != 0 or node["sha256"] is not None:
                raise FXRuntimeValidationError("runtime directory differs")
            directory_paths.add(path)
        elif node["node_type"] == "REGULAR_FILE":
            if node["mode"] != 0o444:
                raise FXRuntimeValidationError("writable runtime generation")
            _integer(node["size"], "runtime file size")
            file_hashes[path] = _hash(node["sha256"], "runtime file")
        else:
            raise FXRuntimeValidationError("runtime node type differs")
    for path in paths:
        parent = PurePosixPath(path).parent
        while str(parent) != ".":
            if str(parent) not in paths:
                raise FXRuntimeValidationError("runtime ancestor missing")
            parent = parent.parent
    expected_authority = {
        "runtime_manifest_constructed": True, "runtime_build_or_install": False,
        "network_or_package_download": False, "database_or_private_value_query": False,
        "reconciliation_execution": False, "downstream_use": False,
    }
    if value["authority"] != expected_authority:
        raise FXRuntimeValidationError("runtime manifest authority differs")
    if dependency is not None:
        required = dict(dependency["project_files"])
        required[dependency["requirements_lock"]["path"]] = dependency["requirements_lock"]["sha256"]
        launcher = dependency["launcher"]
        required[launcher["generation_relative_path"]] = launcher["sha256"]
        site_root = dependency["runtime_authentication"]["site_packages_root"]
        for relative, record in dependency["runtime_authentication"]["site_packages_files"].items():
            required[f"{site_root}/{relative}"] = record["sha256"]
        for path, digest in required.items():
            if file_hashes.get(path) != digest:
                raise FXRuntimeValidationError("runtime tree required file differs")
        if set(file_hashes) != set(required):
            raise FXRuntimeValidationError("runtime tree extra file differs")
        expected_directories = set()
        for path in required:
            parent = PurePosixPath(path).parent
            while str(parent) != ".":
                expected_directories.add(str(parent))
                parent = parent.parent
        if directory_paths != expected_directories:
            raise FXRuntimeValidationError("runtime tree directory universe differs")
    return deepcopy(dict(value))


def _expected_import_policy(
    dependency: Mapping[str, Any],
) -> dict[str, Any]:
    auth = dependency["runtime_authentication"]
    modules: dict[str, dict[str, Any]] = {}
    for name in auth["builtin_modules"]:
        modules[name] = {"origin_class": "BUILTIN", "origin": None, "sha256": None}
    for name in auth["frozen_modules"]:
        modules[name] = {"origin_class": "FROZEN", "origin": None, "sha256": None}
    for name, record in auth["stdlib_files"].items():
        modules[name] = {"origin_class": "FILE", "origin": record["normalized_absolute_path"], "sha256": record["sha256"]}
    root = auth["site_packages_root"]
    for distribution in dependency["installed_distributions"].values():
        for name, relative in distribution["import_origins"].items():
            record = auth["site_packages_files"][relative]
            modules[name] = {"origin_class": "FILE", "origin": f"{root}/{relative}", "sha256": record["sha256"]}
    derived_project_modules, _ = _canonical_project_modules(dependency["project_files"])
    for name, path in derived_project_modules.items():
        if name in modules:
            raise FXRuntimeValidationError("project closure shadow module differs")
        modules[name] = {
            "origin_class": "FILE", "origin": path,
            "sha256": dependency["project_files"][path],
        }
    return {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_authenticated_import_policy",
        "modules": dict(sorted(modules.items())), "namespace_contributors": {},
        "prohibited_mechanisms": ["bytecode", "ctypes", "editable", "pth", "sitecustomize", "usercustomize", "zipimport"],
        "guard_boundaries": ["before_lock", "before_state", "before_environment", "before_engine", "before_database", "before_publication", "before_CAS", "before_return", "before_cleanup"],
    }


def build_import_policy(
    dependency: Mapping[str, Any], *, project_source_bytes: Mapping[str, bytes],
) -> dict[str, Any]:
    _validate_dependency_contract(
        dependency, project_source_bytes=project_source_bytes,
        _allow_synthetic_fixture=dependency.get("artifact", "").endswith("_synthetic_fixture"),
        _skip_external_evidence=True,
    )
    value = _expected_import_policy(dependency)
    validate_import_policy(
        value, dependency, project_source_bytes=project_source_bytes,
    )
    return value


def validate_import_policy(
    value: Mapping[str, Any], dependency: Mapping[str, Any], *,
    project_source_bytes: Mapping[str, bytes],
) -> dict[str, Any]:
    validate_project_module_closure(
        dependency["project_files"], source_bytes=project_source_bytes,
    )
    _exact(value, {"schema_version", "artifact", "modules", "namespace_contributors", "prohibited_mechanisms", "guard_boundaries"}, "import policy")
    if (value["schema_version"], value["artifact"]) != ("1.0", "stage3_outcome_FX_policy_v3_authenticated_import_policy"):
        raise FXRuntimeValidationError("import policy identity differs")
    modules = _sorted_mapping(value["modules"], "import policy modules")
    for name, record in modules.items():
        _ascii(name, "import policy module")
        _exact(record, {"origin_class", "origin", "sha256"}, "import policy module")
        if record["origin_class"] in {"BUILTIN", "FROZEN"}:
            if record["origin"] is not None or record["sha256"] is not None:
                raise FXRuntimeValidationError("import policy intrinsic origin differs")
        elif record["origin_class"] == "FILE":
            _relative(record["origin"], "import policy file origin") if not str(record["origin"]).startswith("/") else _absolute(record["origin"], "import policy file origin")
            _hash(record["sha256"], "import policy file")
        else:
            raise FXRuntimeValidationError("import policy origin class differs")
    if value["namespace_contributors"] != {}:
        raise FXRuntimeValidationError("alternate namespace contributor")
    if dict(value) != _expected_import_policy(dependency):
        raise FXRuntimeValidationError("import policy differs from runtime contract")
    return deepcopy(dict(value))


def validate_launcher_plan(value: Mapping[str, Any], dependency: Mapping[str, Any]) -> dict[str, Any]:
    keys = {
        "interpreter_path", "interpreter_sha256", "launcher_path",
        "launcher_sha256", "arguments", "environment", "lock_held",
        "pre_spawn_tree_sha256", "first_action_tree_sha256", "guard_healthy",
        "trust_model",
    }
    _exact(value, keys, "launcher plan")
    runtime = dependency["interpreter_runtime"]
    if value["interpreter_path"] != runtime["python_executable_path"] or value["interpreter_sha256"] != runtime["python_executable_sha256"]:
        raise FXRuntimeValidationError("launcher interpreter identity differs")
    launcher_path = _absolute(value["launcher_path"], "launcher absolute path")
    if value["launcher_sha256"] != dependency["launcher"]["sha256"]:
        raise FXRuntimeValidationError("launcher hash differs")
    if value["arguments"] != [runtime["python_executable_path"], "-I", "-S", "-B", launcher_path]:
        raise FXRuntimeValidationError("launcher arguments differ")
    if value["environment"] != {"LC_ALL": "C", "PATH": ""}:
        raise FXRuntimeValidationError("launcher environment differs")
    if value["lock_held"] is not True or value["guard_healthy"] is not True:
        raise FXRuntimeValidationError("launcher lock or guard differs")
    if value["pre_spawn_tree_sha256"] != value["first_action_tree_sha256"] or value["pre_spawn_tree_sha256"] != dependency["construction_bindings"]["runtime_tree_manifest_sha256"]:
        raise FXRuntimeValidationError("launcher first-action identity differs")
    if value["trust_model"] != "owner_controlled_same_uid_mutation_excluded":
        raise FXRuntimeValidationError("launcher trust-model claim differs")
    return deepcopy(dict(value))


def build_launcher_plan(**fields: Any) -> dict[str, Any]:
    dependency = fields.pop("dependency", None)
    if not isinstance(dependency, Mapping):
        raise FXRuntimeValidationError("launcher dependency differs")
    value = dict(fields)
    return validate_launcher_plan(value, dependency)


def _validate_preimport_modules(value: Any) -> None:
    if not isinstance(value, list):
        raise FXRuntimeValidationError("preimport modules differ")
    names = []
    for record in value:
        _exact(record, {"name", "origin_class", "origin", "sha256"}, "preimport module")
        names.append(_ascii(record["name"], "preimport module name"))
        if record["origin_class"] in {"BUILTIN", "FROZEN"}:
            if record["origin"] is not None or record["sha256"] is not None:
                raise FXRuntimeValidationError("preimport intrinsic origin differs")
        elif record["origin_class"] == "FILE":
            _absolute(record["origin"], "preimport file origin")
            _hash(record["sha256"], "preimport file")
        else:
            raise FXRuntimeValidationError("preimport origin class differs")
    if names != sorted(set(names)):
        raise FXRuntimeValidationError("preimport module order differs")


def validate_capability_test_result(value: Mapping[str, Any], dependency: Mapping[str, Any]) -> dict[str, Any]:
    keys = {
        "schema_version", "artifact", "as_of_date", "platform", "architecture",
        "invocation", "environment", "capability_flags", "event_sequence",
        "preimport_modules", "process", "captured_streams", "authority",
    }
    _exact(value, keys, "capability test result")
    if (value["schema_version"], value["artifact"], value["platform"], value["architecture"]) != (
        "1.0", "FX_live_run_v24_Darwin_arm64_launch_capability_test_result", "Darwin", "arm64",
    ):
        raise FXRuntimeValidationError("capability test identity differs")
    if not isinstance(value["as_of_date"], str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value["as_of_date"]) is None:
        raise FXRuntimeValidationError("capability date differs")
    invocation = value["invocation"]
    invocation_keys = {
        "executable_path", "executable_sha256", "python_implementation",
        "python_version", "platform_system", "platform_machine", "arguments",
    }
    _exact(invocation, invocation_keys, "capability invocation")
    runtime = dependency["interpreter_runtime"]
    expected_identity = {
        "executable_path": runtime["python_executable_path"],
        "executable_sha256": runtime["python_executable_sha256"],
        "python_implementation": runtime["python_implementation"],
        "python_version": runtime["python_version"],
        "platform_system": runtime["platform_system"],
        "platform_machine": runtime["platform_machine"],
    }
    if any(invocation[key] != expected for key, expected in expected_identity.items()):
        raise FXRuntimeValidationError("capability interpreter identity differs")
    launcher = invocation["arguments"][-1] if isinstance(invocation["arguments"], list) and invocation["arguments"] else None
    _absolute(launcher, "capability launcher path")
    if invocation["arguments"] != ["-I", "-S", "-B", launcher]:
        raise FXRuntimeValidationError("capability arguments differ")
    if value["platform"] != invocation["platform_system"] or value["architecture"] != invocation["platform_machine"]:
        raise FXRuntimeValidationError("capability platform identity differs")
    if value["environment"] != {"LC_ALL": "C", "PATH": ""}:
        raise FXRuntimeValidationError("capability environment differs")
    if value["capability_flags"] != {"site_disabled": True, "bytecode_disabled": True, "isolated": True}:
        raise FXRuntimeValidationError("capability flags differ")
    if value["event_sequence"] != EVENT_SEQUENCE:
        raise FXRuntimeValidationError("capability event sequence differs")
    _validate_preimport_modules(value["preimport_modules"])
    if value["process"] != {"exit_code": 0, "signal": None} or isinstance(value["process"].get("exit_code"), bool):
        raise FXRuntimeValidationError("capability process differs")
    _exact(value["captured_streams"], {"stdout_sha256", "stderr_sha256"}, "captured streams")
    _hash(value["captured_streams"]["stdout_sha256"], "stdout")
    _hash(value["captured_streams"]["stderr_sha256"], "stderr")
    if value["authority"] != CAPABILITY_AUTHORITY:
        raise FXRuntimeValidationError("capability authority differs")
    return deepcopy(dict(value))


def build_capability_test_result(dependency: Mapping[str, Any], **fields: Any) -> dict[str, Any]:
    value = {
        "schema_version": "1.0",
        "artifact": "FX_live_run_v24_Darwin_arm64_launch_capability_test_result",
        "platform": "Darwin", "architecture": "arm64", **fields,
    }
    return validate_capability_test_result(value, dependency)


def build_capability_report(
    result: Mapping[str, Any], dependency: Mapping[str, Any],
    *, test_implementation: Mapping[str, Any], result_bytes: bytes,
) -> dict[str, Any]:
    validate_capability_test_result(result, dependency)
    if parse_canonical_bytes(result_bytes) != result:
        raise FXRuntimeValidationError("capability result canonical binding differs")
    _record(test_implementation, "capability test implementation")
    report = _expected_capability_report(result, test_implementation, result_bytes)
    validate_capability_report(report, result, dependency, result_bytes=result_bytes)
    return report


def _expected_capability_report(
    result: Mapping[str, Any], test_implementation: Mapping[str, Any], result_bytes: bytes,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0", "artifact": "FX_live_run_v24_Darwin_arm64_launch_capability",
        "as_of_date": result["as_of_date"], "platform": result["platform"],
        "architecture": result["architecture"], "python_flags": result["invocation"]["arguments"][:3],
        "environment": deepcopy(result["environment"]),
        "site_disabled": result["capability_flags"]["site_disabled"],
        "bytecode_disabled": result["capability_flags"]["bytecode_disabled"],
        "isolated": result["capability_flags"]["isolated"],
        "preimport_modules": deepcopy(result["preimport_modules"]),
        "test_implementation": dict(test_implementation),
        "test_result": {
            "path": CAPABILITY_RESULT_PATH, "sha256": sha256(result_bytes),
            "exit_code": result["process"]["exit_code"],
            "stdout_sha256": result["captured_streams"]["stdout_sha256"],
            "stderr_sha256": result["captured_streams"]["stderr_sha256"],
        },
        "authority": deepcopy(result["authority"]),
    }


def validate_capability_report(
    value: Mapping[str, Any], result: Mapping[str, Any], dependency: Mapping[str, Any],
    *, result_bytes: bytes,
) -> dict[str, Any]:
    keys = {
        "schema_version", "artifact", "as_of_date", "platform", "architecture",
        "python_flags", "environment", "site_disabled", "bytecode_disabled",
        "isolated", "preimport_modules", "test_implementation", "test_result", "authority",
    }
    _exact(value, keys, "capability report")
    validate_capability_test_result(result, dependency)
    _record(value["test_implementation"], "capability test implementation")
    _exact(value["test_result"], {"path", "sha256", "exit_code", "stdout_sha256", "stderr_sha256"}, "capability report result")
    expected = _expected_capability_report(result, value["test_implementation"], result_bytes)
    if dict(value) != expected:
        raise FXRuntimeValidationError("capability report reconstruction differs")
    return deepcopy(dict(value))


def validate_capability_review(
    value: Mapping[str, Any], *, dependency_bytes: bytes, result_bytes: bytes,
    report_bytes: bytes, test_implementation: Mapping[str, Any],
) -> dict[str, Any]:
    keys = {
        "schema_version", "artifact", "reviewed_dependency_contract",
        "reviewed_report", "reviewed_test_implementation", "reviewed_test_result",
        "reconstruction_verification", "findings", "severity_counts", "verdict", "authority",
    }
    _exact(value, keys, "capability review")
    if (value["schema_version"], value["artifact"]) != ("1.0", "FX_live_run_v24_Darwin_arm64_launch_capability_independent_review"):
        raise FXRuntimeValidationError("capability review identity differs")
    dependency = parse_canonical_bytes(dependency_bytes)
    result = parse_canonical_bytes(result_bytes)
    report = parse_canonical_bytes(report_bytes)
    validate_capability_report(report, result, dependency, result_bytes=result_bytes)
    records = {
        "reviewed_dependency_contract": ("docs/fund/stage3-outcome-FX-policy-v3-live-run-v25-dependency-contract.json", sha256(dependency_bytes)),
        "reviewed_report": (CAPABILITY_REPORT_PATH, sha256(report_bytes)),
        "reviewed_test_result": (CAPABILITY_RESULT_PATH, sha256(result_bytes)),
    }
    for key, (path, digest) in records.items():
        _record(value[key], key)
        if value[key] != {"path": path, "sha256": digest}:
            raise FXRuntimeValidationError(f"{key} binding differs")
    _record(value["reviewed_test_implementation"], "reviewed test implementation")
    if value["reviewed_test_implementation"] != test_implementation or value["reviewed_test_implementation"] != report["test_implementation"]:
        raise FXRuntimeValidationError("reviewed test implementation differs")
    verification = {
        "closed_schemas_verified": True, "hashes_verified": True,
        "result_to_report_exact": True, "runtime_interpreter_identity_verified": True,
        "success_state_verified": True,
    }
    if value["reconstruction_verification"] != verification:
        raise FXRuntimeValidationError("capability review reconstruction differs")
    if value["findings"] != [] or value["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        raise FXRuntimeValidationError("capability review is not clean")
    if value["verdict"] != "pass_eligible_for_runtime_construction" or value["authority"] != REVIEW_AUTHORITY:
        raise FXRuntimeValidationError("capability review disposition differs")
    return deepcopy(dict(value))


def validate_implementation_review(
    value: Mapping[str, Any], dependency: Mapping[str, Any], *, review_bytes: bytes,
) -> dict[str, str]:
    if parse_canonical_bytes(review_bytes) != value:
        raise FXRuntimeValidationError("implementation review canonical binding differs")
    keys = {
        "schema_version", "artifact", "reviewed_design", "reviewed_design_review",
        "reviewed_owner_construction_acceptance", "reviewed_implementation",
        "reviewed_launcher", "reviewed_tests", "findings", "severity_counts",
        "verdict", "authority",
    }
    _exact(value, keys, "implementation review")
    if (value["schema_version"], value["artifact"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_live_run_v25_implementation_independent_review",
    ):
        raise FXRuntimeValidationError("implementation review identity differs")
    authorities = {
        "reviewed_design": (DESIGN_PATH, DESIGN_SHA256),
        "reviewed_design_review": (DESIGN_REVIEW_PATH, DESIGN_REVIEW_SHA256),
        "reviewed_owner_construction_acceptance": (
            CONSTRUCTION_ACCEPTANCE_PATH, CONSTRUCTION_ACCEPTANCE_SHA256,
        ),
    }
    for key, (path, digest) in authorities.items():
        _record(value[key], key)
        if value[key] != {"path": path, "sha256": digest}:
            raise FXRuntimeValidationError("implementation review authority binding differs")
    expected_paths = {
        "reviewed_implementation": IMPLEMENTATION_RELATIVE_PATH,
        "reviewed_launcher": LAUNCHER_RELATIVE_PATH,
        "reviewed_tests": TESTS_RELATIVE_PATH,
    }
    for key, path in expected_paths.items():
        _record(value[key], key)
        if value[key]["path"] != path:
            raise FXRuntimeValidationError("implementation review path differs")
    expected_hashes = {
        "reviewed_implementation": dependency["project_files"].get(IMPLEMENTATION_RELATIVE_PATH),
        "reviewed_launcher": dependency["launcher"]["sha256"],
        "reviewed_tests": dependency["construction_bindings"]["builder_tests_sha256"],
    }
    if any(value[key]["sha256"] != digest for key, digest in expected_hashes.items()):
        raise FXRuntimeValidationError("implementation review hash differs")
    if dependency["construction_bindings"]["builder_path"] != IMPLEMENTATION_RELATIVE_PATH or dependency["construction_bindings"]["builder_tests_path"] != TESTS_RELATIVE_PATH:
        raise FXRuntimeValidationError("implementation construction identity differs")
    if dependency["construction_bindings"]["builder_review_path"] != IMPLEMENTATION_REVIEW_PATH or dependency["construction_bindings"]["builder_review_sha256"] != sha256(review_bytes):
        raise FXRuntimeValidationError("implementation review dependency binding differs")
    if value["findings"] != [] or value["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        raise FXRuntimeValidationError("implementation review is not clean")
    if value["verdict"] != "pass" or value["authority"] != IMPLEMENTATION_REVIEW_AUTHORITY:
        raise FXRuntimeValidationError("implementation review disposition differs")
    return {
        "implementation_sha256": value["reviewed_implementation"]["sha256"],
        "launcher_sha256": value["reviewed_launcher"]["sha256"],
        "tests_sha256": value["reviewed_tests"]["sha256"],
        "implementation_review_sha256": sha256(review_bytes),
    }


def validate_activation_proposal(
    value: Mapping[str, Any], *, proposal_bytes: bytes,
    dependency_bytes: bytes, runtime_manifest_bytes: bytes,
    project_source_bytes: Mapping[str, bytes],
    wheel_inventory_manifest_bytes: bytes, wheel_inventory_result_bytes: bytes,
    wheel_inventory_review_bytes: bytes, wheel_inventory_acceptance_bytes: bytes,
    wheel_inventory_archived_files: Mapping[str, bytes],
    wheel_inventory_ordered_tags: Sequence[str],
    wheel_inventory_resolution_evidence: Mapping[str, Any], result_bytes: bytes,
    report_bytes: bytes, capability_review_bytes: bytes,
    implementation_review_bytes: bytes,
) -> dict[str, Any]:
    if parse_canonical_bytes(proposal_bytes) != value:
        raise FXRuntimeValidationError("activation proposal canonical binding differs")
    _exact(value, {"schema_version", "artifact", "owner_profile_id", "run_id", "bindings", "authorization"}, "activation proposal")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_live_run_activation_proposal",
        OWNER_PROFILE_ID, RUN_ID,
    ):
        raise FXRuntimeValidationError("activation proposal identity differs")
    dependency = parse_canonical_bytes(dependency_bytes)
    result = parse_canonical_bytes(result_bytes)
    report = parse_canonical_bytes(report_bytes)
    capability_review = parse_canonical_bytes(capability_review_bytes)
    implementation_review = parse_canonical_bytes(implementation_review_bytes)
    validate_dependency_contract(
        dependency, runtime_manifest_bytes=runtime_manifest_bytes,
        project_source_bytes=project_source_bytes,
        wheel_inventory_manifest_bytes=wheel_inventory_manifest_bytes,
        wheel_inventory_result_bytes=wheel_inventory_result_bytes,
        wheel_inventory_review_bytes=wheel_inventory_review_bytes,
        wheel_inventory_acceptance_bytes=wheel_inventory_acceptance_bytes,
        wheel_inventory_archived_files=wheel_inventory_archived_files,
        wheel_inventory_ordered_tags=wheel_inventory_ordered_tags,
        wheel_inventory_resolution_evidence=wheel_inventory_resolution_evidence,
    )
    validate_capability_test_result(result, dependency)
    validate_capability_report(report, result, dependency, result_bytes=result_bytes)
    validate_capability_review(
        capability_review, dependency_bytes=dependency_bytes, result_bytes=result_bytes,
        report_bytes=report_bytes, test_implementation=report["test_implementation"],
    )
    identities = validate_implementation_review(
        implementation_review, dependency, review_bytes=implementation_review_bytes,
    )
    if report["test_implementation"]["sha256"] == identities["tests_sha256"]:
        raise FXRuntimeValidationError("capability and implementation test identities collide")
    _exact(value["bindings"], ACTIVATION_BINDING_KEYS, "activation bindings")
    expected = {
        "live_run_design_v3_sha256": DESIGN_SHA256,
        "live_run_design_v3_review_sha256": DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": CONSTRUCTION_ACCEPTANCE_SHA256,
        "implementation_sha256": identities["implementation_sha256"],
        "tests_sha256": identities["tests_sha256"],
        "dependency_contract_sha256": sha256(dependency_bytes),
        "implementation_review_sha256": identities["implementation_review_sha256"],
        "capability_test_result_sha256": sha256(result_bytes),
        "capability_report_sha256": sha256(report_bytes),
        "capability_review_sha256": sha256(capability_review_bytes),
    }
    if dict(value["bindings"]) != expected:
        raise FXRuntimeValidationError("activation binding differs")
    if value["authorization"] != ACTIVATION_AUTHORITY:
        raise FXRuntimeValidationError("activation authority differs")
    if capability_review["reviewed_dependency_contract"]["sha256"] != expected["dependency_contract_sha256"]:
        raise FXRuntimeValidationError("activation review dependency binding differs")
    return deepcopy(dict(value))


def build_activation_proposal(
    *, dependency_bytes: bytes, runtime_manifest_bytes: bytes,
    project_source_bytes: Mapping[str, bytes],
    wheel_inventory_manifest_bytes: bytes, wheel_inventory_result_bytes: bytes,
    wheel_inventory_review_bytes: bytes, wheel_inventory_acceptance_bytes: bytes,
    wheel_inventory_archived_files: Mapping[str, bytes],
    wheel_inventory_ordered_tags: Sequence[str],
    wheel_inventory_resolution_evidence: Mapping[str, Any], result_bytes: bytes,
    report_bytes: bytes, capability_review_bytes: bytes,
    implementation_review_bytes: bytes,
) -> dict[str, Any]:
    dependency = parse_canonical_bytes(dependency_bytes)
    implementation_review = parse_canonical_bytes(implementation_review_bytes)
    identities = validate_implementation_review(
        implementation_review, dependency, review_bytes=implementation_review_bytes,
    )
    value = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_live_run_activation_proposal",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "bindings": {
            "live_run_design_v3_sha256": DESIGN_SHA256,
            "live_run_design_v3_review_sha256": DESIGN_REVIEW_SHA256,
            "owner_construction_acceptance_sha256": CONSTRUCTION_ACCEPTANCE_SHA256,
            "implementation_sha256": identities["implementation_sha256"],
            "tests_sha256": identities["tests_sha256"],
            "dependency_contract_sha256": sha256(dependency_bytes),
            "implementation_review_sha256": identities["implementation_review_sha256"],
            "capability_test_result_sha256": sha256(result_bytes),
            "capability_report_sha256": sha256(report_bytes),
            "capability_review_sha256": sha256(capability_review_bytes),
        },
        "authorization": deepcopy(ACTIVATION_AUTHORITY),
    }
    proposal_bytes = canonical_bytes(value)
    return validate_activation_proposal(
        value, proposal_bytes=proposal_bytes, dependency_bytes=dependency_bytes,
        runtime_manifest_bytes=runtime_manifest_bytes,
        project_source_bytes=project_source_bytes,
        wheel_inventory_manifest_bytes=wheel_inventory_manifest_bytes,
        wheel_inventory_result_bytes=wheel_inventory_result_bytes,
        wheel_inventory_review_bytes=wheel_inventory_review_bytes,
        wheel_inventory_acceptance_bytes=wheel_inventory_acceptance_bytes,
        wheel_inventory_archived_files=wheel_inventory_archived_files,
        wheel_inventory_ordered_tags=wheel_inventory_ordered_tags,
        wheel_inventory_resolution_evidence=wheel_inventory_resolution_evidence,
        result_bytes=result_bytes, report_bytes=report_bytes,
        capability_review_bytes=capability_review_bytes,
        implementation_review_bytes=implementation_review_bytes,
    )


STATE_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "activation_proposal_sha256", "owner_run_acceptance_sha256",
    "implementation_sha256", "state", "generation", "prior_state_sha256",
    "terminal_artifact_sha256",
}
STATE_GENERATIONS = {"AUTHORIZED_NOT_STARTED": 0, "RUNNING": 1, "COMPLETED": 2, "FAILED_TERMINAL": 2}
ACTIVATION_EVIDENCE_KEYS = {
    "dependency_bytes", "runtime_manifest_bytes", "project_source_bytes",
    "wheel_inventory_manifest_bytes",
    "wheel_inventory_result_bytes", "wheel_inventory_review_bytes",
    "wheel_inventory_acceptance_bytes", "wheel_inventory_archived_files",
    "wheel_inventory_ordered_tags", "wheel_inventory_resolution_evidence",
    "result_bytes", "report_bytes",
    "capability_review_bytes", "implementation_review_bytes",
}


def _validate_activation_shell(value: Mapping[str, Any]) -> None:
    _exact(value, {"schema_version", "artifact", "owner_profile_id", "run_id", "bindings", "authorization"}, "activation proposal")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_live_run_activation_proposal", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise FXRuntimeValidationError("activation proposal identity differs")
    _exact(value["bindings"], ACTIVATION_BINDING_KEYS, "activation bindings")
    for digest in value["bindings"].values():
        _hash(digest, "activation binding")
    if value["authorization"] != ACTIVATION_AUTHORITY:
        raise FXRuntimeValidationError("activation authority differs")


def _validate_owner_acceptance(value: Mapping[str, Any], proposal_bytes: bytes) -> None:
    keys = {
        "schema_version", "artifact", "owner_profile_id", "owner_identity", "run_id",
        "accepted_proposal", "authorization",
    }
    _exact(value, keys, "owner run acceptance")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["owner_identity"], value["run_id"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_live_run_owner_acceptance",
        OWNER_PROFILE_ID, OWNER_IDENTITY, RUN_ID,
    ):
        raise FXRuntimeValidationError("owner run acceptance identity differs")
    if value["accepted_proposal"] != {
        "path": "docs/fund/stage3-outcome-FX-policy-v3-live-run-activation-proposal.json",
        "sha256": sha256(proposal_bytes),
    }:
        raise FXRuntimeValidationError("owner run acceptance proposal differs")
    if value["authorization"] != ACTIVATION_AUTHORITY:
        raise FXRuntimeValidationError("owner run acceptance authority differs")


def _validate_terminal_receipt(
    value: Mapping[str, Any], state_name: str, proposal_hash: str,
    acceptance_hash: str, implementation_hash: str,
) -> None:
    keys = {
        "schema_version", "artifact", "owner_profile_id", "run_id",
        "activation_proposal_sha256", "owner_run_acceptance_sha256",
        "implementation_sha256", "terminal_state", "authority",
    }
    _exact(value, keys, "terminal receipt")
    artifact = {
        "COMPLETED": "stage3_outcome_FX_policy_v3_live_run_completed_receipt",
        "FAILED_TERMINAL": "stage3_outcome_FX_policy_v3_live_run_failed_receipt",
    }[state_name]
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"], value["terminal_state"]) != (
        "1.0", artifact, OWNER_PROFILE_ID, RUN_ID, state_name,
    ):
        raise FXRuntimeValidationError("terminal receipt identity differs")
    if (
        value["activation_proposal_sha256"] != proposal_hash
        or value["owner_run_acceptance_sha256"] != acceptance_hash
        or value["implementation_sha256"] != implementation_hash
    ):
        raise FXRuntimeValidationError("terminal receipt binding differs")
    expected_authority = {
        "run_execution_completed": state_name == "COMPLETED",
        "reconciliation_admitted": False, "PIT_use": False,
        "downstream_use": False, "orders": False, "trades": False,
    }
    if value["authority"] != expected_authority:
        raise FXRuntimeValidationError("terminal receipt authority differs")


def validate_state(
    state: Mapping[str, Any], *, activation_proposal_bytes: bytes,
    activation_evidence: Mapping[str, Any], owner_acceptance_bytes: bytes,
    prior_state_bytes: bytes | None = None,
    ancestor_state_bytes: bytes | None = None,
    terminal_receipt_bytes: bytes | None = None,
) -> None:
    _exact(state, STATE_KEYS, "state")
    if (state["schema_version"], state["artifact"], state["owner_profile_id"], state["run_id"]) != (
        "1.0", "stage3_outcome_FX_policy_v3_live_run_state", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise FXRuntimeValidationError("state identity differs")
    proposal = parse_canonical_bytes(activation_proposal_bytes)
    acceptance = parse_canonical_bytes(owner_acceptance_bytes)
    _exact(activation_evidence, ACTIVATION_EVIDENCE_KEYS, "state activation evidence")
    validate_activation_proposal(
        proposal, proposal_bytes=activation_proposal_bytes, **dict(activation_evidence),
    )
    _validate_owner_acceptance(acceptance, activation_proposal_bytes)
    proposal_hash = sha256(activation_proposal_bytes)
    acceptance_hash = sha256(owner_acceptance_bytes)
    if state["activation_proposal_sha256"] != proposal_hash or state["owner_run_acceptance_sha256"] != acceptance_hash:
        raise FXRuntimeValidationError("state activation binding differs")
    if state["implementation_sha256"] != proposal["bindings"]["implementation_sha256"]:
        raise FXRuntimeValidationError("state implementation binding differs")
    if state["state"] not in STATE_GENERATIONS or _integer(state["generation"], "state generation") != STATE_GENERATIONS[state["state"]]:
        raise FXRuntimeValidationError("state generation differs")
    _hash(state["activation_proposal_sha256"], "state activation")
    _hash(state["owner_run_acceptance_sha256"], "state owner acceptance")
    _hash(state["implementation_sha256"], "state implementation")
    if state["state"] == "AUTHORIZED_NOT_STARTED":
        if prior_state_bytes is not None or terminal_receipt_bytes is not None or state["prior_state_sha256"] != "0" * 64 or state["terminal_artifact_sha256"] != "0" * 64:
            raise FXRuntimeValidationError("generation-zero state relation differs")
    elif state["state"] == "RUNNING":
        if prior_state_bytes is None or terminal_receipt_bytes is not None or state["prior_state_sha256"] != sha256(prior_state_bytes) or state["terminal_artifact_sha256"] != "0" * 64:
            raise FXRuntimeValidationError("running state relation differs")
        prior = parse_canonical_bytes(prior_state_bytes)
        if prior.get("state") != "AUTHORIZED_NOT_STARTED":
            raise FXRuntimeValidationError("running prior state differs")
        validate_state(
            prior, activation_proposal_bytes=activation_proposal_bytes,
            activation_evidence=activation_evidence,
            owner_acceptance_bytes=owner_acceptance_bytes,
        )
    else:
        if prior_state_bytes is None or ancestor_state_bytes is None or terminal_receipt_bytes is None or state["prior_state_sha256"] != sha256(prior_state_bytes) or state["terminal_artifact_sha256"] != sha256(terminal_receipt_bytes):
            raise FXRuntimeValidationError("terminal state relation differs")
        prior = parse_canonical_bytes(prior_state_bytes)
        if prior.get("state") != "RUNNING":
            raise FXRuntimeValidationError("terminal prior state differs")
        validate_state(
            prior, activation_proposal_bytes=activation_proposal_bytes,
            activation_evidence=activation_evidence,
            owner_acceptance_bytes=owner_acceptance_bytes,
            prior_state_bytes=ancestor_state_bytes,
        )
        receipt = parse_canonical_bytes(terminal_receipt_bytes)
        _validate_terminal_receipt(
            receipt, state["state"], proposal_hash, acceptance_hash,
            state["implementation_sha256"],
        )


def validate_state_transition(
    prior: Mapping[str, Any], successor: Mapping[str, Any], *,
    activation_proposal_bytes: bytes, activation_evidence: Mapping[str, Any],
    owner_acceptance_bytes: bytes,
    prior_prior_state_bytes: bytes | None = None,
    terminal_receipt_bytes: bytes | None = None,
) -> None:
    prior_bytes = canonical_bytes(prior)
    validate_state(
        prior, activation_proposal_bytes=activation_proposal_bytes,
        activation_evidence=activation_evidence,
        owner_acceptance_bytes=owner_acceptance_bytes,
        prior_state_bytes=prior_prior_state_bytes,
    )
    validate_state(
        successor, activation_proposal_bytes=activation_proposal_bytes,
        activation_evidence=activation_evidence,
        owner_acceptance_bytes=owner_acceptance_bytes,
        prior_state_bytes=prior_bytes, ancestor_state_bytes=prior_prior_state_bytes,
        terminal_receipt_bytes=terminal_receipt_bytes,
    )
    immutable = STATE_KEYS - {"state", "generation", "prior_state_sha256", "terminal_artifact_sha256"}
    if any(prior[key] != successor[key] for key in immutable):
        raise FXRuntimeValidationError("state identity changed")
    if prior["state"] == "AUTHORIZED_NOT_STARTED":
        allowed = {"RUNNING"}
    elif prior["state"] == "RUNNING":
        allowed = {"COMPLETED", "FAILED_TERMINAL"}
    else:
        allowed = set()
    if successor["state"] not in allowed:
        raise FXRuntimeValidationError("state transition differs")


def validate_identity_snapshot(snapshot: Mapping[str, Any], dependency: Mapping[str, Any], result: Mapping[str, Any]) -> None:
    keys = {
        "interpreter_path", "interpreter_sha256", "python_implementation",
        "python_version", "platform_system", "platform_machine",
        "launcher_sha256", "runtime_tree_manifest_sha256", "guard_healthy",
        "lock_held",
    }
    _exact(snapshot, keys, "identity snapshot")
    runtime = dependency["interpreter_runtime"]
    expected = {
        "interpreter_path": runtime["python_executable_path"],
        "interpreter_sha256": runtime["python_executable_sha256"],
        "python_implementation": runtime["python_implementation"],
        "python_version": runtime["python_version"],
        "platform_system": runtime["platform_system"],
        "platform_machine": runtime["platform_machine"],
        "launcher_sha256": dependency["launcher"]["sha256"],
        "runtime_tree_manifest_sha256": dependency["construction_bindings"]["runtime_tree_manifest_sha256"],
        "guard_healthy": True, "lock_held": True,
    }
    if dict(snapshot) != expected:
        raise FXRuntimeValidationError("runtime identity snapshot differs")
    validate_capability_test_result(result, dependency)


def launch_authenticated_runtime() -> None:
    """Argument-free production entrypoint, dormant until a future accepted gate."""

    if ACTIVATION_PROPOSAL_SHA256 is None or OWNER_RUN_ACCEPTANCE_SHA256 is None:
        raise FXRuntimeActivationClosed("FX authenticated runtime v25 activation remains closed")
    raise FXRuntimeActivationClosed("FX authenticated runtime execution is not implemented or authorized")


__all__ = [
    "FXRuntimeActivationClosed", "FXRuntimeValidationError", "build_activation_proposal",
    "build_capability_report", "build_capability_test_result",
    "build_dependency_contract", "build_import_policy", "build_launcher_plan", "build_runtime_tree_manifest",
    "canonical_bytes", "launch_authenticated_runtime", "parse_canonical_bytes", "sha256",
    "validate_activation_proposal", "validate_capability_report",
    "validate_capability_review", "validate_capability_test_result",
    "validate_dependency_contract", "validate_design_authority", "validate_identity_snapshot",
    "validate_implementation_review",
    "validate_import_policy", "validate_launcher_plan", "validate_runtime_tree_manifest",
    "validate_state", "validate_state_transition",
]
