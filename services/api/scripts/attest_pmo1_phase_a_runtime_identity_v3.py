#!/usr/bin/env python3
"""One-shot, bytecode-disabled identity attestation of the PMO1 runtime.

Importing this module performs no filesystem or process activity.  Production
execution is gated by the accepted recovery-successor v1-v4 composite, clean
implementation reviews, and a clean terminal review of runtime recovery.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import selectors
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


WORKSPACE = "${PROJECT_ROOT}"
RUN_ID = "pilot-project_owner-pmo1-runtime-identity-v3-001"
HOST_RUNTIME = "/usr/bin/python3"
HOST_RUNTIME_BYTES = 118880
HOST_RUNTIME_SHA256 = "a961f78075d8e7621ef4f5d764c64ef8a41bf66c0a98ab5cb6ca39b85ce31c93"
MANIFEST_SHA256 = "44a5748873b112a206e887c9a8c0d5f0e30593c6527bbbdce101345424e7a0b5"
CONSTRUCTION_REVIEW_SHA256 = "a58493d87c7074e7debc7784290675d16a7a711330e9525381d75cb3bc29ddd3"
EXECUTABLE_SHA256 = "acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6"
EXECUTABLE_BYTES = 50264
EXPECTED_STDOUT = b"cpython|3.13.12|darwin|arm64|1|1|1\n"
OUTPUT_LIMIT = 128
RUN_TIMEOUT = 3.0
CLEANUP_TIMEOUT = 2.0

DESIGN_HASHES = {
    "v1": "a271027e0918ad20e9975f5f61c3a02ffe9d98a59b486674be5ef6ac8e686bb6",
    "v2": "e80ed6274d65377d57f5d62297990a4456ee07a6188a51ef38a03606d01eb3ee",
    "v3": "caeedacdb4da568d4b1b156ce05a17707844fb64883dbfe44bf09a3c02bbf8ab",
    "v4": "438a7ca9b6edaaeb143e25102a1be2901c53c56cfebb1769dace0b8c1e2c76b6",
}
REQUEST_REVIEW_SHA256 = "b12a00972384623db22af9f75857072c4baee29ecace1e437abb2b588da46574"
ACCEPTANCE_SHA256 = "9101f9e706499738b307706428cc037aaed7091a05f3f8cc1d3e5ff603670aef"

DESIGN_RELS = {
    "v1": "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v1-owner-decision-request-2026-08-12.json",
    "v2": "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v2-contract-closure-owner-decision-request-2026-08-12.json",
    "v3": "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v3-implementation-only-owner-decision-request-2026-08-12.json",
    "v4": "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v4-deterministic-closure-owner-decision-request-2026-08-12.json",
}
REVIEW_REL = "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v3-owner-decision-request-independent-review-2026-08-12.json"
ACCEPTANCE_REL = "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v4-owner-acceptance-2026-08-12.json"
IMPLEMENTATION_REVIEW_REL = "docs/fund/PMO1-phase-A-runtime-identity-v3-remediation-2-independent-review-2026-08-12.json"
EXECUTION_ACCEPTANCE_REL = "docs/fund/PMO1-phase-A-runtime-identity-v3-execution-owner-acceptance-2026-08-12.json"
RECOVERY_SUCCESS_REL = "docs/fund/PMO1-phase-A-runtime-recovery-v1-success-receipt-2026-08-12.json"
RECOVERY_FAILURE_REL = "docs/fund/PMO1-phase-A-runtime-recovery-v1-failure-receipt-2026-08-12.json"
RECOVERY_TERMINAL_REVIEW_REL = "docs/fund/PMO1-phase-A-runtime-recovery-v1-terminal-independent-review-2026-08-12.json"
CONSTRUCTION_REVIEW_REL = "docs/fund/PMO1-phase-A-runtime-construction-v7-terminal-independent-review-2026-08-12.json"
MANIFEST_REL = "docs/fund/private/PMO1-phase-A-runtime-construction-v7-tree-manifest.json"
SCRIPT_REL = "services/api/scripts/attest_pmo1_phase_a_runtime_identity_v3.py"
TEST_REL = "services/api/tests/test_attest_pmo1_phase_a_runtime_identity_v3.py"
RUNTIME_REL = "services/api/.fund-runtime/cpython-3.13.12"
EXECUTABLE_REL = RUNTIME_REL + "/bin/python3.13"
EXECUTABLE_ABS = WORKSPACE + "/" + EXECUTABLE_REL

OUTPUTS = {
    "authority_marker_final": "docs/fund/.PMO1-phase-A-runtime-identity-v3-authority-consumed.json",
    "authority_marker_pending": "docs/fund/.PMO1-phase-A-runtime-identity-v3-authority-consumed.json.pending",
    "private_execution_evidence_final": "docs/fund/private/PMO1-phase-A-runtime-identity-v3-execution-evidence.json",
    "private_execution_evidence_pending": "docs/fund/private/.PMO1-phase-A-runtime-identity-v3-execution-evidence.json.pending",
    "public_receipt_final": "docs/fund/PMO1-phase-A-runtime-identity-v3-public-receipt-2026-08-12.json",
    "public_receipt_pending": "docs/fund/.PMO1-phase-A-runtime-identity-v3-public-receipt-2026-08-12.json.pending",
    "failure_receipt_final": "docs/fund/PMO1-phase-A-runtime-identity-v3-failure-receipt-2026-08-12.json",
    "failure_receipt_pending": "docs/fund/.PMO1-phase-A-runtime-identity-v3-failure-receipt-2026-08-12.json.pending",
}
OUTPUT_ORDER = tuple(OUTPUTS)

IDENTITY_CODE = "import os,sys;u=os.uname();print('%s|%d.%d.%d|%s|%s|%d|%d|%d'%(sys.implementation.name,*sys.version_info[:3],sys.platform,u.machine,sys.flags.isolated,sys.flags.no_site,sys.flags.dont_write_bytecode))"
CHILD_ARGV = [EXECUTABLE_ABS, "-B", "-I", "-S", "-E", "-c", IDENTITY_CODE]
EXPECTED_ARGV = [
    HOST_RUNTIME, SCRIPT_REL,
    "--request-v1", DESIGN_RELS["v1"], "--request-v2", DESIGN_RELS["v2"],
    "--request-v3", DESIGN_RELS["v3"], "--request-v4", DESIGN_RELS["v4"],
    "--request-review", REVIEW_REL,
    "--owner-acceptance", ACCEPTANCE_REL, "--implementation-review", IMPLEMENTATION_REVIEW_REL,
    "--execution-acceptance", EXECUTION_ACCEPTANCE_REL,
]

O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)


class IdentityError(Exception):
    """Fail-closed error carrying a governed terminal code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def require(condition: bool, message: str, code: str = "EVIDENCE_CONFLICT") -> None:
    if not condition:
        raise IdentityError(code, message)


def canonical_json(value: Any) -> bytes:
    try:
        return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    except (TypeError, ValueError) as exc:
        raise IdentityError("EVIDENCE_CONFLICT", "value is not canonicalizable") from exc


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def exact_keys(value: Any, keys: Iterable[str], label: str) -> None:
    require(type(value) is dict and set(value) == set(keys), label + " keys differ")


def lowercase_sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def positive_int(value: Any) -> bool:
    return type(value) is int and value > 0


def read_all(fd: int, maximum: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: List[bytes] = []
    size = 0
    while True:
        chunk = os.read(fd, min(1024 * 1024, maximum + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        require(size <= maximum, "file exceeds bound")
    return b"".join(chunks)


def parse_json(raw: bytes, canonical: bool) -> Dict[str, Any]:
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, IdentityError) as exc:
        raise IdentityError("EVIDENCE_CONFLICT", "invalid JSON evidence") from exc
    require(type(value) is dict, "JSON evidence must be an object")
    if canonical:
        require(raw == canonical_json(value), "JSON evidence is not canonical")
    return value


def _unique_object(pairs: Sequence[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _open_dir_at(parent_fd: int, name: str) -> int:
    require(name not in ("", ".", "..") and "/" not in name, "invalid directory component")
    fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY, dir_fd=parent_fd)
    require(stat.S_ISDIR(os.fstat(fd).st_mode), "expected directory")
    return fd


class DescriptorTree:
    """Retained no-follow directory ancestry rooted at the trusted workspace."""

    REQUIRED = (
        "services", "services/api", "services/api/.fund-runtime",
        RUNTIME_REL, RUNTIME_REL + "/bin", "services/api/scripts", "services/api/tests",
        "docs", "docs/fund", "docs/fund/private",
    )

    def __init__(self, workspace: str = WORKSPACE):
        self.workspace = workspace
        self.fds: Dict[str, int] = {}

    def __enter__(self) -> "DescriptorTree":
        root = os.open(self.workspace, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY)
        require(stat.S_ISDIR(os.fstat(root).st_mode), "workspace is not a directory")
        self.fds[""] = root
        try:
            for path in self.REQUIRED:
                parent, name = path.rsplit("/", 1) if "/" in path else ("", path)
                self.fds[path] = _open_dir_at(self.fds[parent], name)
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    def close(self) -> None:
        for fd in reversed(list(self.fds.values())):
            try:
                os.close(fd)
            except OSError:
                pass
        self.fds.clear()

    def parent_and_name(self, relative: str) -> Tuple[int, str]:
        parent, name = relative.rsplit("/", 1)
        require(parent in self.fds and name not in ("", ".", "..") and "/" not in name,
                "path ancestry is not retained")
        return self.fds[parent], name

    def read(self, relative: str, maximum: int = 64 * 1024 * 1024) -> Tuple[bytes, os.stat_result]:
        parent, name = self.parent_and_name(relative)
        fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=parent)
        try:
            before = os.fstat(fd)
            require(stat.S_ISREG(before.st_mode), "expected regular evidence file")
            require(before.st_size <= maximum, "evidence exceeds bound")
            raw = read_all(fd, maximum)
            after = os.fstat(fd)
            require((before.st_dev, before.st_ino, before.st_mode, before.st_size) ==
                    (after.st_dev, after.st_ino, after.st_mode, after.st_size),
                    "evidence descriptor changed")
            require(len(raw) == after.st_size, "short evidence read")
            return raw, after
        finally:
            os.close(fd)


def _mode(info: os.stat_result) -> str:
    return "%04o" % stat.S_IMODE(info.st_mode)


def _read_bound(tree: DescriptorTree, relative: str, expected_sha: Optional[str],
                canonical: bool, mode: str = "0644", maximum: int = 64 * 1024 * 1024) -> Tuple[Dict[str, Any], str]:
    raw, info = tree.read(relative, maximum)
    require(_mode(info) == mode, relative + " mode differs")
    digest = sha256_bytes(raw)
    if expected_sha is not None:
        require(digest == expected_sha, relative + " hash differs")
    return parse_json(raw, canonical), digest


def _expected_reviewed_requests() -> Dict[str, Any]:
    return {key: {"path": DESIGN_RELS[key], "sha256": DESIGN_HASHES[key]} for key in sorted(DESIGN_RELS)}


def validate_gates(tree: DescriptorTree) -> Tuple[Dict[str, str], Dict[str, str]]:
    requests: Dict[str, Dict[str, Any]] = {}
    for version in sorted(DESIGN_RELS):
        requests[version], _ = _read_bound(tree, DESIGN_RELS[version], DESIGN_HASHES[version], False)

    review, review_hash = _read_bound(tree, REVIEW_REL, REQUEST_REVIEW_SHA256, False)
    expected_review = {
        "artifact": "PMO1_phase_A_runtime_recovery_and_identity_successor_v1_v4_composite_independent_review",
        "authority_assessment": {"identity_successor_execution": False, "implementation_only": True,
                                 "investment_and_data_prohibitions_preserved": True,
                                 "runtime_recovery_execution": False},
        "findings": [],
        "reviewed_composite": {"v1_sha256": DESIGN_HASHES["v1"], "v2_sha256": DESIGN_HASHES["v2"],
                               "v3_sha256": DESIGN_HASHES["v3"], "v4_path": DESIGN_RELS["v4"],
                               "v4_sha256": DESIGN_HASHES["v4"]},
        "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True,
                     "no_files_modified": True, "runtime_executed": False},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verified": ["exact seven-field identity output",
                     "deterministic pending final malformed contradictory and interrupted-authority outcomes",
                     "evidence-only reentry cannot mutate the runtime or invoke the identity child",
                     "a later exact owner decision is mandatory before real recovery or identity execution",
                     "only implementation synthetic testing and independent implementation review are positively authorized"],
        "verdict": "pass_for_owner_acceptance_of_implementation_only",
    }
    require(review == expected_review and review_hash == REQUEST_REVIEW_SHA256, "request review differs")

    acceptance, acceptance_hash = _read_bound(tree, ACCEPTANCE_REL, ACCEPTANCE_SHA256, False)
    expected_acceptance = {
        "accepted_authority": requests["v4"]["authority_requested"],
        "accepted_composite": {key + "_sha256": DESIGN_HASHES[key] for key in sorted(DESIGN_HASHES)},
        "accepted_review_sha256": REQUEST_REVIEW_SHA256,
        "artifact": "PMO1_phase_A_runtime_recovery_and_identity_successor_v4_owner_acceptance",
        "owner_profile_id": "pilot_project_owner_personal_fund", "schema_version": "1.0",
        "status": "accepted_for_implementation_synthetic_testing_and_independent_review_only",
    }
    require(acceptance == expected_acceptance and acceptance_hash == ACCEPTANCE_SHA256, "owner acceptance differs")

    implementation_hashes = {}
    for relative in (SCRIPT_REL, TEST_REL):
        raw, info = tree.read(relative, 8 * 1024 * 1024)
        require(_mode(info) == "0644", "implementation mode differs")
        implementation_hashes[relative] = sha256_bytes(raw)
    implementation, implementation_review_hash = _read_bound(tree, IMPLEMENTATION_REVIEW_REL, None, True)
    governing = {
        "owner_acceptance": ACCEPTANCE_SHA256, "request_review": REQUEST_REVIEW_SHA256,
        "v1_request": DESIGN_HASHES["v1"], "v2_request": DESIGN_HASHES["v2"],
        "v3_request": DESIGN_HASHES["v3"], "v4_request": DESIGN_HASHES["v4"],
    }
    evidence = implementation.get("test_evidence") if type(implementation) is dict else None
    expected_implementation = {
        "artifact": "PMO1_phase_A_runtime_identity_v3_implementation_independent_review",
        "findings": [], "governing_hashes": governing,
        "reviewed_files": {key: implementation_hashes[key] for key in sorted(implementation_hashes)},
        "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True, "no_files_modified": True},
        "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "test_evidence": evidence, "verdict": "pass_for_later_owner_execution_gate",
    }
    require(type(evidence) is dict and set(evidence) == {"passed", "synthetic_only", "test_file", "tests_run"},
            "implementation test evidence keys differ")
    require(evidence["passed"] is True and evidence["synthetic_only"] is True and
            evidence["test_file"] == TEST_REL and positive_int(evidence["tests_run"]),
            "implementation tests differ")
    require(implementation == expected_implementation, "implementation review differs")

    recovery_success, recovery_success_hash = _read_bound(tree, RECOVERY_SUCCESS_REL, None, True, mode="0600")
    require(recovery_success.get("artifact") == "PMO1_phase_A_runtime_recovery_v1_success_receipt" and
            recovery_success.get("status") == "RECOVERY_COMPLETE" and
            recovery_success.get("runtime_tree_manifest_sha256") == MANIFEST_SHA256,
            "recovery success gate differs")
    require(not _exists(tree, RECOVERY_FAILURE_REL), "recovery failure gate exists")
    recovery_review, recovery_review_hash = _read_bound(tree, RECOVERY_TERMINAL_REVIEW_REL, None, True)
    exact_keys(recovery_review, ["artifact", "findings", "reviewed_success_receipt_sha256", "reviewer",
                                "runtime_tree_manifest_sha256", "schema_version", "severity_counts", "verdict"],
               "recovery terminal review")
    require(recovery_review == {
        "artifact": "PMO1_phase_A_runtime_recovery_v1_terminal_independent_review",
        "findings": [], "reviewed_success_receipt_sha256": recovery_success_hash,
        "reviewer": {"identity": "independent_codex_reviewer",
                     "independent_from_implementation_and_execution": True,
                     "no_files_modified": True},
        "runtime_tree_manifest_sha256": MANIFEST_SHA256, "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": "accept_runtime_recovery_complete",
    }, "recovery terminal review differs")

    execution, execution_hash = _read_bound(tree, EXECUTION_ACCEPTANCE_REL, None, True)
    exact_keys(execution, ["artifact", "authority", "bindings", "owner_profile_id", "run_id",
                           "schema_version", "status"], "execution acceptance")
    require(execution == {
        "artifact": "PMO1_phase_A_runtime_identity_v3_execution_owner_acceptance",
        "authority": {"identity_successor_execution": True, "runtime_recovery_execution": False,
                      "allocation": False, "deployment": False, "orders": False, "trades": False},
        "bindings": {"implementation_review_sha256": implementation_review_hash,
                     "recovery_success_sha256": recovery_success_hash,
                     "recovery_terminal_review_sha256": recovery_review_hash,
                     "script_sha256": implementation_hashes[SCRIPT_REL],
                     "tests_sha256": implementation_hashes[TEST_REL]},
        "owner_profile_id": "pilot_project_owner_personal_fund", "run_id": RUN_ID,
        "schema_version": "1.0", "status": "accepted_for_exactly_one_identity_v3_attempt_only",
    }, "execution acceptance differs")

    construction, _ = _read_bound(tree, CONSTRUCTION_REVIEW_REL, CONSTRUCTION_REVIEW_SHA256, False)
    require(construction.get("verdict") == "accept_filesystem_construction_complete_and_internally_consistent" and
            construction.get("reviewed_outputs", {}).get("tree_manifest_sha256") == MANIFEST_SHA256 and
            construction.get("execution_claims", {}).get("constructed_runtime_executed") is False,
            "construction terminal review differs")
    governing.update({"recovery_success": recovery_success_hash,
                      "recovery_terminal_review": recovery_review_hash,
                      "execution_acceptance": execution_hash})
    return governing, implementation_hashes


def parse_manifest(tree: DescriptorTree) -> List[Dict[str, Any]]:
    value, _ = _read_bound(tree, MANIFEST_REL, MANIFEST_SHA256, True, mode="0600",
                           maximum=64 * 1024 * 1024)
    exact_keys(value, ["archive_sha256", "artifact", "destination_root", "entries", "run_id", "schema_version"], "manifest")
    require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_tree_manifest" and
            value["archive_sha256"] == "740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37" and
            value["destination_root"] == RUNTIME_REL and
            value["run_id"] == "pilot-project_owner-pmo1-runtime-construction-v7-001" and
            value["schema_version"] == "1.0" and type(value["entries"]) is list and len(value["entries"]) == 2051,
            "manifest envelope differs")
    paths = []
    for entry in value["entries"]:
        require(type(entry) is dict and isinstance(entry.get("path"), str) and entry["path"].isascii(),
                "manifest entry differs")
        kind = entry.get("type")
        if kind == "directory":
            exact_keys(entry, ["mode", "path", "type"], "manifest directory")
            require(entry["mode"] == "0755", "manifest directory mode differs")
        elif kind == "regular_file":
            exact_keys(entry, ["bytes", "mode", "path", "sha256", "type"], "manifest file")
            require(type(entry["bytes"]) is int and not isinstance(entry["bytes"], bool) and entry["bytes"] >= 0 and
                    entry["mode"] in ("0644", "0755") and lowercase_sha(entry["sha256"]),
                    "manifest file identity differs")
        elif kind == "symbolic_link":
            exact_keys(entry, ["path", "target", "type"], "manifest symlink")
            require(isinstance(entry["target"], str) and entry["target"].isascii(), "manifest symlink differs")
        else:
            raise IdentityError("EVIDENCE_CONFLICT", "manifest entry type differs")
        paths.append(entry["path"])
    require(len(paths) == 2051 and paths == sorted(paths, key=lambda item: item.encode("ascii")) and len(set(paths)) == len(paths),
            "manifest paths differ")
    return value["entries"]


def _file_hash(fd: int, expected_size: int) -> Tuple[str, os.stat_result]:
    before = os.fstat(fd)
    require(stat.S_ISREG(before.st_mode) and before.st_size == expected_size, "runtime file identity differs", "TREE_AUTHENTICATION")
    raw = read_all(fd, expected_size)
    after = os.fstat(fd)
    require((before.st_dev, before.st_ino, before.st_mode, before.st_size) ==
            (after.st_dev, after.st_ino, after.st_mode, after.st_size),
            "runtime file changed", "TREE_AUTHENTICATION")
    return sha256_bytes(raw), after


def authenticate_runtime_tree(root_fd: int, manifest: Sequence[Mapping[str, Any]]) -> str:
    root_info = os.fstat(root_fd)
    require(stat.S_ISDIR(root_info.st_mode) and _mode(root_info) == "0755", "runtime root differs", "TREE_AUTHENTICATION")
    observed: List[Dict[str, Any]] = []
    regular_identities: set = set()

    def visit(directory_fd: int, prefix: str) -> None:
        try:
            names = os.listdir(directory_fd)
        except OSError as exc:
            raise IdentityError("TREE_AUTHENTICATION", "runtime enumeration failed") from exc
        for name in sorted(names, key=lambda item: item.encode("ascii")):
            require(name not in (".", "..") and "/" not in name and name.isascii(), "invalid runtime entry", "TREE_AUTHENTICATION")
            path = prefix + "/" + name if prefix else name
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                observed.append({"mode": _mode(info), "path": path, "type": "directory"})
                child = _open_dir_at(directory_fd, name)
                try:
                    visit(child, path)
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                require(info.st_nlink == 1, "hard-linked runtime file", "TREE_AUTHENTICATION")
                fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=directory_fd)
                try:
                    digest, final = _file_hash(fd, info.st_size)
                finally:
                    os.close(fd)
                identity = (final.st_dev, final.st_ino)
                require(identity not in regular_identities, "duplicate runtime inode", "TREE_AUTHENTICATION")
                regular_identities.add(identity)
                observed.append({"bytes": final.st_size, "mode": _mode(final), "path": path,
                                 "sha256": digest, "type": "regular_file"})
            elif stat.S_ISLNK(info.st_mode):
                observed.append({"path": path, "target": os.readlink(name, dir_fd=directory_fd), "type": "symbolic_link"})
            else:
                raise IdentityError("TREE_AUTHENTICATION", "unexpected runtime entry type")

    visit(root_fd, "")
    observed.sort(key=lambda item: item["path"].encode("ascii"))
    require(observed == list(manifest), "runtime tree differs from manifest", "TREE_AUTHENTICATION")
    return MANIFEST_SHA256


def executable_identity(bin_fd: int, retained_fd: Optional[int] = None) -> Tuple[int, Dict[str, Any]]:
    fd = retained_fd if retained_fd is not None else os.open("python3.13", os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=bin_fd)
    try:
        digest, info = _file_hash(fd, EXECUTABLE_BYTES)
        require(_mode(info) == "0755" and digest == EXECUTABLE_SHA256, "runtime executable differs", "TREE_AUTHENTICATION")
        path_info = os.stat("python3.13", dir_fd=bin_fd, follow_symlinks=False)
        require((info.st_dev, info.st_ino, info.st_mode, info.st_size) ==
                (path_info.st_dev, path_info.st_ino, path_info.st_mode, path_info.st_size),
                "runtime executable path differs", "TREE_AUTHENTICATION")
        return fd, {"bytes": info.st_size, "device": info.st_dev, "inode": info.st_ino,
                    "mode": _mode(info), "sha256": digest}
    except Exception:
        if retained_fd is None:
            os.close(fd)
        raise


@dataclass(frozen=True)
class ChildResult:
    code: Optional[str]
    exit_code: Optional[int]
    stdout: bytes
    stderr: bytes


def _drain(fd: int, buffer: bytearray) -> bool:
    eof = False
    while True:
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            break
        if not chunk:
            eof = True
            break
        remaining = OUTPUT_LIMIT + 1 - len(buffer)
        if remaining > 0:
            buffer.extend(chunk[:remaining])
    return eof


def supervise_child(popen_factory: Callable[..., Any] = subprocess.Popen,
                    selector_factory: Callable[[], Any] = selectors.DefaultSelector,
                    monotonic: Callable[[], float] = time.monotonic) -> ChildResult:
    process = popen_factory(CHILD_ARGV, executable=EXECUTABLE_ABS, shell=False, cwd=WORKSPACE,
                            env={}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, close_fds=True, text=False)
    selector: Optional[Any] = None
    kill_sent = False
    reaped = False

    def kill_once() -> None:
        nonlocal kill_sent
        if process.poll() is None and not kill_sent:
            process.kill()
            kill_sent = True

    def reap() -> Tuple[Optional[int], bool]:
        nonlocal reaped
        if reaped:
            return process.poll(), False
        deadline_exceeded = False
        try:
            result = process.wait(timeout=CLEANUP_TIMEOUT)
        except subprocess.TimeoutExpired:
            deadline_exceeded = True
            kill_once()
            result = process.wait()
        reaped = True
        return result, deadline_exceeded

    try:
        require(process.stdout is not None and process.stderr is not None, "child pipes unavailable")
        streams = {process.stdout.fileno(): ("stdout", bytearray()),
                   process.stderr.fileno(): ("stderr", bytearray())}
        for fd in streams:
            os.set_blocking(fd, False)
        selector = selector_factory()
        for fd in streams:
            selector.register(fd, selectors.EVENT_READ)
        start = monotonic()
        deadline = start + RUN_TIMEOUT
        eof: set = set()
        classified: Optional[str] = None
        cleanup_deadline: Optional[float] = None
        while True:
            now = monotonic()
            active_deadline = cleanup_deadline if classified is not None else deadline
            timeout = max(0.0, active_deadline - now)
            for key, _ in selector.select(timeout):
                fd = key.fd
                if _drain(fd, streams[fd][1]):
                    eof.add(fd)
                    try:
                        selector.unregister(fd)
                    except Exception:
                        pass
            stdout = streams[process.stdout.fileno()][1]
            stderr = streams[process.stderr.fileno()][1]
            if classified is None:
                if len(stdout) > OUTPUT_LIMIT:
                    classified = "STDOUT_LIMIT"
                elif len(stderr) > OUTPUT_LIMIT:
                    classified = "STDERR_LIMIT"
                elif monotonic() >= deadline and (process.poll() is None or len(eof) < 2):
                    classified = "TIMEOUT"
                if classified is not None:
                    kill_once()
                    cleanup_deadline = monotonic() + CLEANUP_TIMEOUT
            if process.poll() is not None and len(eof) == 2:
                break
            if classified is not None and monotonic() >= cleanup_deadline:  # type: ignore[operator]
                for file_object in (process.stdout, process.stderr):
                    try:
                        file_object.close()
                    except Exception:
                        pass
                kill_once()
                exit_code, _ = reap()
                return ChildResult("CLEANUP_DEADLINE", exit_code, bytes(stdout), bytes(stderr))
        exit_code, cleanup_expired = reap()
        stdout_bytes = bytes(streams[process.stdout.fileno()][1])
        stderr_bytes = bytes(streams[process.stderr.fileno()][1])
        if cleanup_expired:
            return ChildResult("CLEANUP_DEADLINE", exit_code, stdout_bytes, stderr_bytes)
        if classified is not None:
            return ChildResult(classified, exit_code, stdout_bytes, stderr_bytes)
        if exit_code != 0:
            return ChildResult("CHILD_EXIT", exit_code, stdout_bytes, stderr_bytes)
        if stderr_bytes != b"":
            return ChildResult("STDERR_DIFFER", exit_code, stdout_bytes, stderr_bytes)
        if stdout_bytes != EXPECTED_STDOUT:
            return ChildResult("STDOUT_DIFFER", exit_code, stdout_bytes, stderr_bytes)
        return ChildResult(None, exit_code, stdout_bytes, stderr_bytes)
    except BaseException:
        kill_once()
        captured = {"stdout": bytearray(), "stderr": bytearray()}
        if "streams" in locals():
            for _, (name, buffer) in streams.items():
                captured[name] = buffer
        for file_object, name in ((getattr(process, "stdout", None), "stdout"),
                                  (getattr(process, "stderr", None), "stderr")):
            if file_object is None:
                continue
            try:
                os.set_blocking(file_object.fileno(), False)
                _drain(file_object.fileno(), captured[name])
            except Exception:
                pass
        exit_code, cleanup_expired = reap()
        if cleanup_expired:
            return ChildResult("CLEANUP_DEADLINE", exit_code,
                               bytes(captured["stdout"]), bytes(captured["stderr"]))
        raise
    finally:
        try:
            if selector is not None:
                try:
                    selector.close()
                except Exception:
                    # Selector cleanup must neither mask the classified result nor
                    # prevent the process from being reaped.
                    pass
        finally:
            if not reaped:
                kill_once()
                for file_object in (getattr(process, "stdout", None), getattr(process, "stderr", None)):
                    if file_object is None:
                        continue
                    try:
                        os.set_blocking(file_object.fileno(), False)
                        _drain(file_object.fileno(), bytearray())
                    except Exception:
                        pass
                reap()


def _parent_name(tree: DescriptorTree, relative: str) -> Tuple[int, str]:
    return tree.parent_and_name(relative)


def _lstat_at(parent: int, name: str) -> Optional[os.stat_result]:
    try:
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None


def atomic_publish(tree: DescriptorTree, pending_rel: str, final_rel: str,
                   value: Mapping[str, Any], final_mode: int) -> str:
    pending_parent, pending_name = _parent_name(tree, pending_rel)
    final_parent, final_name = _parent_name(tree, final_rel)
    require(pending_parent == final_parent, "pending and final parents differ")
    raw = canonical_json(value)
    fd = os.open(pending_name, os.O_RDWR | os.O_CREAT | os.O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                 0o600, dir_fd=pending_parent)
    try:
        before = os.fstat(fd)
        view = memoryview(raw)
        while view:
            written = os.write(fd, view)
            require(written > 0, "short evidence write", "EVIDENCE_CONFLICT")
            view = view[written:]
        os.fchmod(fd, final_mode)
        os.fsync(fd)
        observed = read_all(fd, len(raw))
        after = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and stat.S_ISREG(after.st_mode) and
                (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino) and
                after.st_size == len(raw) and stat.S_IMODE(after.st_mode) == final_mode and observed == raw,
                "pending publication verification failed")
        os.link(pending_name, final_name, src_dir_fd=pending_parent, dst_dir_fd=final_parent, follow_symlinks=False)
        final_info = os.stat(final_name, dir_fd=final_parent, follow_symlinks=False)
        require((final_info.st_dev, final_info.st_ino, final_info.st_size) ==
                (after.st_dev, after.st_ino, after.st_size), "published final differs")
        os.fsync(final_parent)
        os.unlink(pending_name, dir_fd=pending_parent)
        os.fsync(pending_parent)
        return sha256_bytes(raw)
    finally:
        os.close(fd)


def _read_output(tree: DescriptorTree, relative: str, mode: str) -> Tuple[Dict[str, Any], bytes, os.stat_result]:
    raw, info = tree.read(relative, 4 * 1024 * 1024)
    require(_mode(info) == mode, "output mode differs")
    return parse_json(raw, True), raw, info


def recover_pending(tree: DescriptorTree, pending_key: str, final_key: Optional[str],
                    expected: Optional[bytes], allow_orphan: bool) -> Optional[str]:
    pending_rel = OUTPUTS[pending_key]
    parent, name = _parent_name(tree, pending_rel)
    try:
        value, raw, pending_info = _read_output(tree, pending_rel, "0600" if "public_receipt" not in pending_key else "0644")
        del value
    except FileNotFoundError:
        return None
    if expected is not None:
        require(raw == expected, "pending bytes differ")
    if final_key is not None:
        try:
            _, final_raw, final_info = _read_output(tree, OUTPUTS[final_key],
                                                    "0644" if final_key == "public_receipt_final" else "0600")
        except FileNotFoundError:
            final_info = None
            final_raw = b""
        if final_info is not None:
            require((pending_info.st_dev, pending_info.st_ino) == (final_info.st_dev, final_info.st_ino) and raw == final_raw,
                    "pending/final identity differs")
        else:
            require(allow_orphan, "unexplained orphan pending")
    else:
        require(allow_orphan, "orphan pending forbidden")
    digest = sha256_bytes(raw)
    os.unlink(name, dir_fd=parent)
    os.fsync(parent)
    return digest


def promote_pending(tree: DescriptorTree, pending_key: str, final_key: str) -> str:
    """Publish an already validated pending file without rewriting its bytes."""
    pending_parent, pending_name = _parent_name(tree, OUTPUTS[pending_key])
    final_parent, final_name = _parent_name(tree, OUTPUTS[final_key])
    _, raw, before = _read_output(
        tree, OUTPUTS[pending_key], "0644" if pending_key == "public_receipt_pending" else "0600")
    require(_lstat_at(final_parent, final_name) is None, "pending final already exists")
    os.link(pending_name, final_name, src_dir_fd=pending_parent, dst_dir_fd=final_parent,
            follow_symlinks=False)
    final = os.stat(final_name, dir_fd=final_parent, follow_symlinks=False)
    require((before.st_dev, before.st_ino, before.st_size) ==
            (final.st_dev, final.st_ino, final.st_size), "promoted final differs")
    os.fsync(final_parent)
    os.unlink(pending_name, dir_fd=pending_parent)
    os.fsync(pending_parent)
    return sha256_bytes(raw)


def authority_marker(governing: Mapping[str, str], implementation: Mapping[str, str]) -> Dict[str, Any]:
    return {
        "artifact": "PMO1_phase_A_runtime_identity_v3_authority_marker",
        "authority": "one_identity_process_only_no_private_research_or_investment_actions",
        "construction_hashes": {"manifest": MANIFEST_SHA256, "terminal_review": CONSTRUCTION_REVIEW_SHA256},
        "governing_hashes": dict(governing), "implementation_hashes": dict(implementation),
        "run_id": RUN_ID, "schema_version": "1.0", "status": "CONSUMED",
    }


ZERO_AUTHORITY = {
    "allocation": False, "deployment": False, "forecast_outcome_access": False,
    "historical_execution": False, "orders": False, "phase_B": False,
    "phase_C": False, "private_feature_access": False, "runtime_operation": False,
    "trades": False,
}


def public_receipt() -> Dict[str, Any]:
    return {
        "artifact": "PMO1_phase_A_runtime_identity_v3_public_receipt", "authority": ZERO_AUTHORITY,
        "executable": {"architecture": "arm64", "bytes": EXECUTABLE_BYTES, "implementation": "CPython",
                       "mode": "0755", "path": EXECUTABLE_REL, "platform": "macOS",
                       "sha256": EXECUTABLE_SHA256, "version": "3.13.12"},
        "schema_version": "1.0", "status": "authenticated_runtime_identity_complete",
    }


def private_evidence(marker_hash: str, pre: Mapping[str, Any], post: Mapping[str, Any],
                     child: ChildResult) -> Dict[str, Any]:
    require(child.code is None and child.exit_code == 0, "cannot publish unsuccessful private evidence")
    require(pre["device"] == post["device"] and pre["inode"] == post["inode"] and pre == post,
            "executable identity changed", "POST_RUNTIME_DRIFT")
    return {
        "artifact": "PMO1_phase_A_runtime_identity_v3_private_execution_evidence",
        "authority": "identity_evidence_only_no_successor_use",
        "child": {"argv_sha256": sha256_bytes(canonical_json(CHILD_ARGV)), "exit_code": 0,
                  "stderr_ascii": child.stderr.decode("ascii"), "stderr_sha256": sha256_bytes(child.stderr),
                  "stdout_ascii": child.stdout.decode("ascii"), "stdout_sha256": sha256_bytes(child.stdout)},
        "executable_post": dict(post), "executable_pre": dict(pre), "marker_sha256": marker_hash,
        "run_id": RUN_ID, "runtime_tree_post_manifest_sha256": MANIFEST_SHA256,
        "runtime_tree_pre_manifest_sha256": MANIFEST_SHA256, "schema_version": "1.0",
        "status": "IDENTITY_PROCESS_COMPLETE",
    }


ERRNO_NAMES = {errno.EACCES: "EACCES", errno.EIO: "EIO", errno.ELOOP: "ELOOP",
               errno.ENAMETOOLONG: "ENAMETOOLONG", errno.ENOTDIR: "ENOTDIR"}
if hasattr(errno, "ESTALE"):
    ERRNO_NAMES[getattr(errno, "ESTALE")] = "ESTALE"


def path_snapshot(tree: DescriptorTree) -> List[Dict[str, Any]]:
    result = []
    for sequence, key in enumerate(OUTPUT_ORDER, 1):
        relative = OUTPUTS[key]
        parent, name = _parent_name(tree, relative)
        error = None
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                observed = "PRESENT_REGULAR"
            elif stat.S_ISDIR(info.st_mode):
                observed = "PRESENT_DIRECTORY"
            elif stat.S_ISLNK(info.st_mode):
                observed = "PRESENT_SYMLINK"
            else:
                observed = "PRESENT_OTHER"
        except FileNotFoundError:
            observed = "ABSENT"
        except OSError as exc:
            observed = "LOOKUP_ERROR"
            error = ERRNO_NAMES.get(exc.errno, "UNKNOWN")
        result.append({"errno": error, "path": relative, "result": observed, "sequence": sequence})
    return result


def failure_receipt(tree: DescriptorTree, marker_hash: str, code: str,
                    orphan_hashes: Mapping[str, Optional[str]]) -> Dict[str, Any]:
    allowed = {"CHILD_EXIT", "CLEANUP_DEADLINE", "EVIDENCE_CONFLICT", "INTERRUPTED_AFTER_AUTHORITY",
               "POST_RUNTIME_DRIFT", "STDERR_DIFFER", "STDERR_LIMIT", "STDOUT_DIFFER", "STDOUT_LIMIT",
               "TIMEOUT", "TREE_AUTHENTICATION"}
    require(code in allowed, "invalid failure code")
    expected_keys = {"authority_marker_pending", "failure_receipt_pending",
                     "private_execution_evidence_pending", "public_receipt_pending"}
    require(set(orphan_hashes) == expected_keys and all(value is None or lowercase_sha(value) for value in orphan_hashes.values()),
            "orphan pending hashes differ")
    return {
        "artifact": "PMO1_phase_A_runtime_identity_v3_failure_receipt",
        "authority": "terminal_evidence_only_no_retry_or_successor_use", "error_code": code,
        "marker_sha256": marker_hash, "observed_paths": path_snapshot(tree),
        "orphan_pending_hashes": dict(orphan_hashes), "run_id": RUN_ID,
        "schema_version": "1.0", "status": "FAILED_NO_RETRY",
    }


def _exists(tree: DescriptorTree, relative: str) -> bool:
    parent, name = _parent_name(tree, relative)
    return _lstat_at(parent, name) is not None


def _valid_snapshot(value: Any) -> bool:
    if type(value) is not list or len(value) != len(OUTPUT_ORDER):
        return False
    result_enum = {"ABSENT", "PRESENT_REGULAR", "PRESENT_DIRECTORY", "PRESENT_SYMLINK",
                   "PRESENT_OTHER", "LOOKUP_ERROR"}
    errno_enum = {"EACCES", "EIO", "ELOOP", "ENAMETOOLONG", "ENOTDIR", "ESTALE", "UNKNOWN"}
    for index, (key, row) in enumerate(zip(OUTPUT_ORDER, value), 1):
        if type(row) is not dict or set(row) != {"errno", "path", "result", "sequence"}:
            return False
        if row["sequence"] != index or type(row["sequence"]) is not int or isinstance(row["sequence"], bool):
            return False
        if row["path"] != OUTPUTS[key] or row["result"] not in result_enum:
            return False
        if (row["result"] == "LOOKUP_ERROR") != (row["errno"] in errno_enum):
            return False
        if row["result"] != "LOOKUP_ERROR" and row["errno"] is not None:
            return False
    return True


def _validate_private_evidence(value: Any, marker_hash: str) -> None:
    exact_keys(value, ["artifact", "authority", "child", "executable_post", "executable_pre",
                       "marker_sha256", "run_id", "runtime_tree_post_manifest_sha256",
                       "runtime_tree_pre_manifest_sha256", "schema_version", "status"], "private evidence")
    require(value["artifact"] == "PMO1_phase_A_runtime_identity_v3_private_execution_evidence" and
            value["authority"] == "identity_evidence_only_no_successor_use" and
            value["marker_sha256"] == marker_hash and value["run_id"] == RUN_ID and
            value["runtime_tree_pre_manifest_sha256"] == MANIFEST_SHA256 and
            value["runtime_tree_post_manifest_sha256"] == MANIFEST_SHA256 and
            value["schema_version"] == "1.0" and value["status"] == "IDENTITY_PROCESS_COMPLETE",
            "private evidence envelope differs")
    expected_child = {"argv_sha256": sha256_bytes(canonical_json(CHILD_ARGV)), "exit_code": 0,
                      "stderr_ascii": "", "stderr_sha256": sha256_bytes(b""),
                      "stdout_ascii": EXPECTED_STDOUT.decode("ascii"),
                      "stdout_sha256": sha256_bytes(EXPECTED_STDOUT)}
    require(value["child"] == expected_child, "private child evidence differs")
    for executable in (value["executable_pre"], value["executable_post"]):
        exact_keys(executable, ["bytes", "device", "inode", "mode", "sha256"], "private executable")
        require(executable["bytes"] == EXECUTABLE_BYTES and positive_int(executable["device"]) and
                positive_int(executable["inode"]) and executable["mode"] == "0755" and
                executable["sha256"] == EXECUTABLE_SHA256, "private executable identity differs")
    require(value["executable_pre"] == value["executable_post"], "private executable drift differs")


def _validate_terminal(tree: DescriptorTree, key: str, marker_hash: str) -> None:
    value, raw, _ = _read_output(tree, OUTPUTS[key], "0644" if key == "public_receipt_final" else "0600")
    if key == "public_receipt_final":
        require(value == public_receipt(), "public receipt differs")
        private, _, _ = _read_output(tree, OUTPUTS["private_execution_evidence_final"], "0600")
        _validate_private_evidence(private, marker_hash)
    else:
        exact_keys(value, ["artifact", "authority", "error_code", "marker_sha256", "observed_paths",
                           "orphan_pending_hashes", "run_id", "schema_version", "status"], "failure receipt")
        allowed = {"CHILD_EXIT", "CLEANUP_DEADLINE", "EVIDENCE_CONFLICT", "INTERRUPTED_AFTER_AUTHORITY",
                   "POST_RUNTIME_DRIFT", "STDERR_DIFFER", "STDERR_LIMIT", "STDOUT_DIFFER", "STDOUT_LIMIT",
                   "TIMEOUT", "TREE_AUTHENTICATION"}
        orphan_keys = {"authority_marker_pending", "failure_receipt_pending",
                       "private_execution_evidence_pending", "public_receipt_pending"}
        require(value["artifact"] == "PMO1_phase_A_runtime_identity_v3_failure_receipt" and
                value["authority"] == "terminal_evidence_only_no_retry_or_successor_use" and
                value["error_code"] in allowed and value["marker_sha256"] == marker_hash and
                _valid_snapshot(value["observed_paths"]) and type(value["orphan_pending_hashes"]) is dict and
                set(value["orphan_pending_hashes"]) == orphan_keys and
                all(item is None or lowercase_sha(item) for item in value["orphan_pending_hashes"].values()) and
                value["run_id"] == RUN_ID and value["schema_version"] == "1.0" and
                value["status"] == "FAILED_NO_RETRY",
                "failure receipt differs")
    del raw


def _validate_pending_value(tree: DescriptorTree, pending_key: str, marker_hash: str) -> None:
    value, _, _ = _read_output(tree, OUTPUTS[pending_key],
                               "0644" if pending_key == "public_receipt_pending" else "0600")
    if pending_key == "private_execution_evidence_pending":
        _validate_private_evidence(value, marker_hash)
        return
    if pending_key == "public_receipt_pending":
        require(value == public_receipt(), "public receipt pending differs")
        private, _, _ = _read_output(tree, OUTPUTS["private_execution_evidence_final"], "0600")
        _validate_private_evidence(private, marker_hash)
        return
    require(pending_key == "failure_receipt_pending", "unsupported pending terminal")
    allowed = {"CHILD_EXIT", "CLEANUP_DEADLINE", "EVIDENCE_CONFLICT", "INTERRUPTED_AFTER_AUTHORITY",
               "POST_RUNTIME_DRIFT", "STDERR_DIFFER", "STDERR_LIMIT", "STDOUT_DIFFER", "STDOUT_LIMIT",
               "TIMEOUT", "TREE_AUTHENTICATION"}
    exact_keys(value, ["artifact", "authority", "error_code", "marker_sha256", "observed_paths",
                       "orphan_pending_hashes", "run_id", "schema_version", "status"], "failure pending")
    require(value["artifact"] == "PMO1_phase_A_runtime_identity_v3_failure_receipt" and
            value["authority"] == "terminal_evidence_only_no_retry_or_successor_use" and
            value["error_code"] in allowed and value["marker_sha256"] == marker_hash and
            _valid_snapshot(value["observed_paths"]) and value["run_id"] == RUN_ID and
            value["schema_version"] == "1.0" and value["status"] == "FAILED_NO_RETRY",
            "failure pending differs")


PAIR_STATES = ("ABSENT", "PENDING", "FINAL", "BOTH")


def classify_publication_state(authority: str, private: str, public: str, failure: str) -> str:
    """Classify all four publication pairs before evidence-specific validation."""
    states = (authority, private, public, failure)
    require(all(item in PAIR_STATES for item in states), "unknown publication pair state")
    if authority == "ABSENT":
        return "FRESH" if states[1:] == ("ABSENT", "ABSENT", "ABSENT") else "CONFLICT"
    if authority == "PENDING":
        return "PREFLIGHT_MARKER_PENDING" if states[1:] == ("ABSENT", "ABSENT", "ABSENT") else "CONFLICT"

    public_final = public in ("FINAL", "BOTH")
    failure_final = failure in ("FINAL", "BOTH")
    if public_final and failure_final:
        return "CONFLICT"
    if public_final:
        return "PUBLIC_TERMINAL" if failure == "ABSENT" and private in ("FINAL", "BOTH") else "CONFLICT"
    if failure_final:
        return "FAILURE_TERMINAL" if public == "ABSENT" and private in ("ABSENT", "FINAL", "BOTH") else "CONFLICT"
    if public == "PENDING":
        return "PUBLIC_PENDING" if failure == "ABSENT" and private in ("FINAL", "BOTH") else "CONFLICT"
    if failure == "PENDING":
        return "FAILURE_PENDING" if public == "ABSENT" and private in ("ABSENT", "FINAL", "BOTH") else "CONFLICT"
    if private in ("PENDING", "FINAL", "BOTH"):
        return "PRIVATE_CONTINUE"
    return "INTERRUPTED_AFTER_AUTHORITY"


def publication_pair_states(tree: DescriptorTree) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for pair in ("authority_marker", "private_execution_evidence", "public_receipt", "failure_receipt"):
        pending = _exists(tree, OUTPUTS[pair + "_pending"])
        final = _exists(tree, OUTPUTS[pair + "_final"])
        result[pair] = "BOTH" if pending and final else "PENDING" if pending else "FINAL" if final else "ABSENT"
    return result


def _fresh_preflight(tree: DescriptorTree, marker: Mapping[str, Any]) -> None:
    marker_raw = canonical_json(marker)
    finals = [key for key in OUTPUT_ORDER if key.endswith("_final")]
    for key in finals:
        require(not _exists(tree, OUTPUTS[key]), "governed final already exists")
    for key in OUTPUT_ORDER:
        if not key.endswith("_pending"):
            continue
        if key == "authority_marker_pending" and _exists(tree, OUTPUTS[key]):
            recover_pending(tree, key, None, marker_raw, True)
        else:
            require(not _exists(tree, OUTPUTS[key]), "unexplained pending evidence")


def _publish_failure(tree: DescriptorTree, marker_hash: str, code: str,
                     marker_raw: bytes) -> None:
    require(not _exists(tree, OUTPUTS["public_receipt_final"]), "success terminal already exists")
    recovered: Dict[str, Optional[str]] = {
        "authority_marker_pending": recover_pending(
            tree, "authority_marker_pending", "authority_marker_final", marker_raw, False),
        "failure_receipt_pending": None,
        "private_execution_evidence_pending": None,
        "public_receipt_pending": None,
    }
    if _exists(tree, OUTPUTS["failure_receipt_final"]):
        _validate_terminal(tree, "failure_receipt_final", marker_hash)
        return
    if _exists(tree, OUTPUTS["failure_receipt_pending"]):
        _validate_pending_value(tree, "failure_receipt_pending", marker_hash)
        promote_pending(tree, "failure_receipt_pending", "failure_receipt_final")
        _validate_terminal(tree, "failure_receipt_final", marker_hash)
        return
    require(not _exists(tree, OUTPUTS["private_execution_evidence_pending"]) and
            not _exists(tree, OUTPUTS["public_receipt_pending"]),
            "success-related pending evidence requires evidence-only reentry")
    value = failure_receipt(tree, marker_hash, code, recovered)
    atomic_publish(tree, OUTPUTS["failure_receipt_pending"], OUTPUTS["failure_receipt_final"], value, 0o600)


def run_identity(tree: DescriptorTree, popen_factory: Callable[..., Any] = subprocess.Popen,
                 selector_factory: Callable[[], Any] = selectors.DefaultSelector,
                 monotonic: Callable[[], float] = time.monotonic) -> str:
    governing, implementation = validate_gates(tree)
    manifest = parse_manifest(tree)
    marker = authority_marker(governing, implementation)
    marker_raw = canonical_json(marker)
    marker_hash = sha256_bytes(marker_raw)
    pair_states = publication_pair_states(tree)
    action = classify_publication_state(
        pair_states["authority_marker"], pair_states["private_execution_evidence"],
        pair_states["public_receipt"], pair_states["failure_receipt"])
    require(action != "CONFLICT", "publication pair state conflict")

    marker_exists = pair_states["authority_marker"] in ("FINAL", "BOTH")
    if marker_exists:
        value, raw, _ = _read_output(tree, OUTPUTS["authority_marker_final"], "0600")
        require(value == marker and raw == marker_raw, "authority marker differs")
        if _exists(tree, OUTPUTS["authority_marker_pending"]):
            recover_pending(tree, "authority_marker_pending", "authority_marker_final", marker_raw, False)
        if pair_states["private_execution_evidence"] == "BOTH":
            recover_pending(tree, "private_execution_evidence_pending",
                            "private_execution_evidence_final", None, False)
        if action in ("PUBLIC_TERMINAL", "FAILURE_TERMINAL"):
            terminal = "public_receipt_final" if action == "PUBLIC_TERMINAL" else "failure_receipt_final"
            _validate_terminal(tree, terminal, marker_hash)
            pending = terminal.replace("_final", "_pending")
            if _exists(tree, OUTPUTS[pending]):
                recover_pending(tree, pending, terminal, None, False)
            permitted = {pending, "private_execution_evidence_pending"}
            if _exists(tree, OUTPUTS["private_execution_evidence_final"]):
                private, _, _ = _read_output(tree, OUTPUTS["private_execution_evidence_final"], "0600")
                _validate_private_evidence(private, marker_hash)
                permitted.add("private_execution_evidence_final")
            for key in OUTPUT_ORDER:
                if key not in permitted and key != terminal and key != "authority_marker_final":
                    require(not _exists(tree, OUTPUTS[key]), "unrelated terminal evidence")
            return "COMPLETE" if action == "PUBLIC_TERMINAL" else "FAILED_NO_RETRY"

        if action in ("PUBLIC_PENDING", "FAILURE_PENDING"):
            pending = "public_receipt_pending" if action == "PUBLIC_PENDING" else "failure_receipt_pending"
            if _exists(tree, OUTPUTS["private_execution_evidence_final"]):
                private, _, _ = _read_output(tree, OUTPUTS["private_execution_evidence_final"], "0600")
                _validate_private_evidence(private, marker_hash)
            _validate_pending_value(tree, pending, marker_hash)
            final = pending.replace("_pending", "_final")
            promote_pending(tree, pending, final)
            _validate_terminal(tree, final, marker_hash)
            return "COMPLETE" if final == "public_receipt_final" else "FAILED_NO_RETRY"

        require(action in ("PRIVATE_CONTINUE", "INTERRUPTED_AFTER_AUTHORITY"),
                "unhandled publication pair state")
        private_pending = _exists(tree, OUTPUTS["private_execution_evidence_pending"])
        private_final = _exists(tree, OUTPUTS["private_execution_evidence_final"])
        if private_pending:
            _validate_pending_value(tree, "private_execution_evidence_pending", marker_hash)
            promote_pending(tree, "private_execution_evidence_pending", "private_execution_evidence_final")
            private_final = True
        if private_final:
            private, _, _ = _read_output(tree, OUTPUTS["private_execution_evidence_final"], "0600")
            _validate_private_evidence(private, marker_hash)
            try:
                authenticate_runtime_tree(tree.fds[RUNTIME_REL], manifest)
                fd, current = executable_identity(tree.fds[RUNTIME_REL + "/bin"])
                os.close(fd)
                require(current == private["executable_post"], "retained executable differs", "POST_RUNTIME_DRIFT")
            except IdentityError:
                _publish_failure(tree, marker_hash, "INTERRUPTED_AFTER_AUTHORITY", marker_raw)
                return "FAILED_NO_RETRY"
            atomic_publish(tree, OUTPUTS["public_receipt_pending"], OUTPUTS["public_receipt_final"],
                           public_receipt(), 0o644)
            return "COMPLETE"
        _publish_failure(tree, marker_hash, "INTERRUPTED_AFTER_AUTHORITY", marker_raw)
        return "FAILED_NO_RETRY"

    require(action in ("FRESH", "PREFLIGHT_MARKER_PENDING"), "invalid preauthority publication state")
    _fresh_preflight(tree, marker)
    authenticate_runtime_tree(tree.fds[RUNTIME_REL], manifest)
    host_raw_fd = os.open(HOST_RUNTIME, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW)
    try:
        host_digest, host_info = _file_hash(host_raw_fd, HOST_RUNTIME_BYTES)
        require(host_digest == HOST_RUNTIME_SHA256 and stat.S_ISREG(host_info.st_mode), "host launcher differs")
    finally:
        os.close(host_raw_fd)
    executable_fd, pre = executable_identity(tree.fds[RUNTIME_REL + "/bin"])
    try:
        try:
            atomic_publish(tree, OUTPUTS["authority_marker_pending"], OUTPUTS["authority_marker_final"], marker, 0o600)
        except Exception:
            if _exists(tree, OUTPUTS["authority_marker_final"]):
                _publish_failure(tree, marker_hash, "INTERRUPTED_AFTER_AUTHORITY", marker_raw)
            raise
        child = supervise_child(popen_factory, selector_factory, monotonic)
        if child.code is not None:
            _publish_failure(tree, marker_hash, child.code, marker_raw)
            return "FAILED_NO_RETRY"
        _, post = executable_identity(tree.fds[RUNTIME_REL + "/bin"], executable_fd)
        authenticate_runtime_tree(tree.fds[RUNTIME_REL], manifest)
        if pre != post:
            _publish_failure(tree, marker_hash, "POST_RUNTIME_DRIFT", marker_raw)
            return "FAILED_NO_RETRY"
        private = private_evidence(marker_hash, pre, post, child)
        atomic_publish(tree, OUTPUTS["private_execution_evidence_pending"],
                       OUTPUTS["private_execution_evidence_final"], private, 0o600)
        atomic_publish(tree, OUTPUTS["public_receipt_pending"], OUTPUTS["public_receipt_final"],
                       public_receipt(), 0o644)
        return "COMPLETE"
    except IdentityError as exc:
        if _exists(tree, OUTPUTS["authority_marker_final"]) and not _exists(tree, OUTPUTS["public_receipt_final"]):
            _publish_failure(tree, marker_hash, exc.code, marker_raw)
        raise
    except Exception:
        if _exists(tree, OUTPUTS["authority_marker_final"]) and not _exists(tree, OUTPUTS["public_receipt_final"]):
            _publish_failure(tree, marker_hash, "EVIDENCE_CONFLICT", marker_raw)
        raise
    finally:
        os.close(executable_fd)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    for version in ("v1", "v2", "v3", "v4"):
        parser.add_argument("--request-" + version, required=True)
    parser.add_argument("--request-review", required=True)
    parser.add_argument("--owner-acceptance", required=True)
    parser.add_argument("--implementation-review", required=True)
    parser.add_argument("--execution-acceptance", required=True)
    args = parser.parse_args(argv)
    supplied = [HOST_RUNTIME, SCRIPT_REL]
    for version in ("v1", "v2", "v3", "v4"):
        supplied.extend(["--request-" + version, getattr(args, "request_" + version)])
    supplied.extend(["--request-review", args.request_review, "--owner-acceptance", args.owner_acceptance,
                     "--implementation-review", args.implementation_review,
                     "--execution-acceptance", args.execution_acceptance])
    require(supplied == EXPECTED_ARGV, "governed invocation differs")
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    parse_args(sys.argv[1:] if argv is None else argv)
    with DescriptorTree() as tree:
        status = run_identity(tree)
    return 0 if status in ("COMPLETE", "FAILED_NO_RETRY") else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ACCEPTANCE_SHA256", "CHILD_ARGV", "ChildResult", "DescriptorTree", "DESIGN_HASHES",
    "IdentityError", "MANIFEST_SHA256", "OUTPUTS", "REQUEST_REVIEW_SHA256", "RUN_ID",
    "atomic_publish", "authenticate_runtime_tree", "authority_marker", "canonical_json",
    "failure_receipt", "main", "parse_args", "parse_json", "path_snapshot", "private_evidence",
    "public_receipt", "recover_pending", "run_identity", "sha256_bytes", "supervise_child",
    "validate_gates",
]
