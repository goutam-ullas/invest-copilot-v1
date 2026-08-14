#!/usr/bin/env python3
"""Governed, non-resumable PMO1 runtime recovery state machine.

Importing this module has no filesystem or process side effects.  The production
entry point remains dormant until a later owner decision binds the implementation
hashes and clean review.  Tests exercise ``RecoveryEngine`` only inside synthetic
descriptor-rooted workspaces.
"""

from __future__ import annotations

import errno
import ctypes
import hashlib
import json
import os
import stat
import struct
import sys
import zlib
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


RUN_ID = "pilot-project_owner-pmo1-runtime-recovery-v1-001"
WORKSPACE = "${PROJECT_ROOT}"
SCRIPT_REL = "services/api/scripts/recover_pmo1_phase_a_runtime_v1.py"
TEST_REL = "services/api/tests/test_recover_pmo1_phase_a_runtime_v1.py"
ACCEPTANCE_REL = "docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v4-owner-acceptance-2026-08-12.json"
ACCEPTANCE_SHA256 = "9101f9e706499738b307706428cc037aaed7091a05f3f8cc1d3e5ff603670aef"
COMPOSITE_V4_SHA256 = "438a7ca9b6edaaeb143e25102a1be2901c53c56cfebb1769dace0b8c1e2c76b6"
COMPOSITE_REVIEW_SHA256 = "b12a00972384623db22af9f75857072c4baee29ecace1e437abb2b588da46574"
MANIFEST_REL = "docs/fund/private/PMO1-phase-A-runtime-construction-v7-tree-manifest.json"
MANIFEST_SHA256 = "44a5748873b112a206e887c9a8c0d5f0e30593c6527bbbdce101345424e7a0b5"
PRODUCTION_BINDINGS = {
    "v1": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v1-owner-decision-request-2026-08-12.json",
           "a271027e0918ad20e9975f5f61c3a02ffe9d98a59b486674be5ef6ac8e686bb6"),
    "v1_review": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v1-owner-decision-request-independent-review-2026-08-12.json",
                  "b290c99771704615035a4e718e69e2af3df67d3d5cda16e209e7cf3930f0674c"),
    "v2": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v2-contract-closure-owner-decision-request-2026-08-12.json",
           "e80ed6274d65377d57f5d62297990a4456ee07a6188a51ef38a03606d01eb3ee"),
    "v2_review": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v2-contract-closure-independent-review-2026-08-12.json",
                  "84a7dbab72c7a0d9c313ea04a42d5a518897e14b926667447e3cb005a6d5511e"),
    "v3": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v3-implementation-only-owner-decision-request-2026-08-12.json",
           "caeedacdb4da568d4b1b156ce05a17707844fb64883dbfe44bf09a3c02bbf8ab"),
    "composite_review": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v3-owner-decision-request-independent-review-2026-08-12.json",
                         COMPOSITE_REVIEW_SHA256),
    "v4": ("docs/fund/PMO1-phase-A-runtime-recovery-and-identity-successor-v4-deterministic-closure-owner-decision-request-2026-08-12.json",
           COMPOSITE_V4_SHA256),
    "acceptance": (ACCEPTANCE_REL, ACCEPTANCE_SHA256),
    "manifest": (MANIFEST_REL, MANIFEST_SHA256),
}
EXPECTED_CLI = tuple(item for key in ("v1", "v1_review", "v2", "v2_review", "v3",
                                      "composite_review", "v4", "acceptance", "manifest")
                     for item in ("--" + key.replace("_", "-"), PRODUCTION_BINDINGS[key][0]))
FUTURE_EXECUTION_AUTHORIZATION_REL = \
    "docs/fund/PMO1-phase-A-runtime-recovery-v1-execution-authorization-2026-08-12.json"
FUTURE_CLEAN_REVIEW_REL = \
    "docs/fund/PMO1-phase-A-runtime-recovery-v1-remediation-4-independent-review-2026-08-12.json"
EXECUTION_CLI_SUFFIX = ("--execute", "--execution-authorization", FUTURE_EXECUTION_AUTHORIZATION_REL,
                        "--execution-authorization-sha256")
TRUST_MODEL = {
    "concurrent_writer": False,
    "owner_controls_workspace": True,
    "source_path_race": "irreducible_between_final_lstat_and_renameatx_np_and_excluded_by_owner_trust",
    "destination_absence": "kernel_atomic_RENAME_EXCL",
}
O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
RENAME_EXCL = 0x00000004

PRODUCTION_CHANGED = {
    "lib/python3.13/encodings/__pycache__/__init__.cpython-313.pyc": {
        "archive_member": "python/lib/python3.13/encodings/__pycache__/__init__.cpython-313.pyc",
        "archive_mode": "0664", "current_bytes": 6097, "current_mode": "0644",
        "current_sha256": "9c02ded7c75940b80a51979dd8a9485afcafca86920ae995bb27166f74a33224",
        "restored_bytes": 6100, "restored_mode": "0644",
        "restored_sha256": "71fd5aca6f33d3a76cf66b8788b2fbbc0b6583b5026d809e321422565fd2631a"},
    "lib/python3.13/encodings/__pycache__/aliases.cpython-313.pyc": {
        "archive_member": "python/lib/python3.13/encodings/__pycache__/aliases.cpython-313.pyc",
        "archive_mode": "0664", "current_bytes": 12465, "current_mode": "0644",
        "current_sha256": "03c2f67fcdcc91a29994c9cdec8a6b42da4118f4658b0021da1f350d70cf513b",
        "restored_bytes": 12468, "restored_mode": "0644",
        "restored_sha256": "139d16b81a50c6d9bf0b2c17805296c8b89dd3c511f7ad460ca2c4663d59b29c"},
    "lib/python3.13/encodings/__pycache__/utf_8.cpython-313.pyc": {
        "archive_member": "python/lib/python3.13/encodings/__pycache__/utf_8.cpython-313.pyc",
        "archive_mode": "0664", "current_bytes": 2364, "current_mode": "0644",
        "current_sha256": "e430e7eb76a7f27b81ac71764b04b0b2a52b6a56fb47567aa1cbbb28f5667745",
        "restored_bytes": 2367, "restored_mode": "0644",
        "restored_sha256": "cdced9755469c3511b82d9c0dda1a46183e616cae45b311643cb41d6bc996d1c"},
}


class RecoveryError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def require(condition: bool, message: str, code: str = "EVIDENCE_CONFLICT") -> None:
    if not condition:
        raise RecoveryError(code, message)


def canonical_json(value: Any) -> bytes:
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"
    except (TypeError, ValueError) as exc:
        raise RecoveryError("EVIDENCE_CONFLICT", "value is not canonicalizable") from exc
    return raw


def parse_canonical_json(raw: bytes) -> Dict[str, Any]:
    try:
        value = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RecoveryError("EVIDENCE_CONFLICT", "invalid canonical JSON") from exc
    require(type(value) is dict and canonical_json(value) == raw, "noncanonical JSON")
    return value


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_all(fd: int, limit: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, min(1024 * 1024, limit + 1 - total))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        total += len(chunk)
        require(total <= limit, "bounded read exceeded", "ARCHIVE_AUTHENTICATION")


def _write_all(fd: int, raw: bytes, code: str = "PUBLICATION_FAILURE") -> None:
    view = memoryview(raw)
    while view:
        written = os.write(fd, view)
        require(written > 0, "short write", code)
        view = view[written:]


def _valid_component(value: str) -> bool:
    return bool(value) and value not in (".", "..") and "/" not in value and "\0" not in value


def _components(relative: str) -> List[str]:
    require(relative and not relative.startswith("/"), "path must be relative")
    parts = relative.split("/")
    require(all(_valid_component(part) and part.isascii() for part in parts), "path is not normalized")
    return parts


def _open_dir_at(parent_fd: int, name: str) -> int:
    require(_valid_component(name), "invalid directory component")
    return os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY, dir_fd=parent_fd)


def _walk_parent(root_fd: int, relative: str) -> Tuple[int, str]:
    parts = _components(relative)
    current = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = _open_dir_at(current, part)
            os.close(current)
            current = child
        return current, parts[-1]
    except Exception:
        os.close(current)
        raise


def _read_regular_at(parent_fd: int, name: str, limit: int) -> Tuple[bytes, os.stat_result]:
    fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=parent_fd)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_size <= limit, "expected bounded regular file")
        raw = _read_all(fd, limit)
        after = os.fstat(fd)
        require((before.st_dev, before.st_ino, before.st_size) ==
                (after.st_dev, after.st_ino, after.st_size), "descriptor changed")
        require(len(raw) == after.st_size, "short descriptor read")
        return raw, after
    finally:
        os.close(fd)


def _load_darwin_renameatx_np() -> Any:
    """Load the raw Darwin syscall pointer before final source authentication."""
    require(sys.platform == "darwin", "RENAME_EXCL requires Darwin", "RUNTIME_MUTATION_FAILURE")
    libc = ctypes.CDLL(None, use_errno=True)
    function = getattr(libc, "renameatx_np", None)
    require(function is not None, "renameatx_np is unavailable", "RUNTIME_MUTATION_FAILURE")
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    function.restype = ctypes.c_int
    return function


@dataclass(frozen=True)
class ArchivePolicy:
    compressed_bytes: int
    compressed_sha256: str
    uncompressed_bytes: int
    uncompressed_sha256: str
    member_count: int
    regular_count: int
    symlink_count: int
    selected: Mapping[str, Mapping[str, Any]]
    max_members: int = 4096
    max_file_bytes: int = 134217728
    max_total_bytes: int = 1073741824


def _cstring(field: bytes, label: str, allow_empty: bool = False,
             allow_full_width: bool = False, ignore_tail: bool = False) -> str:
    nul = field.find(b"\0")
    if nul < 0:
        require(allow_full_width, label + " lacks NUL", "ARCHIVE_AUTHENTICATION")
        raw = field
    else:
        require(ignore_tail or field[nul:] == b"\0" * (len(field) - nul),
                label + " padding differs", "ARCHIVE_AUTHENTICATION")
        raw = field[:nul]
    require(allow_empty or bool(raw), label + " is empty", "ARCHIVE_AUTHENTICATION")
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise RecoveryError("ARCHIVE_AUTHENTICATION", label + " is non-ASCII") from exc


def _octal(field: bytes, label: str) -> int:
    require(field and not field[0] & 0x80, label + " uses base-256", "ARCHIVE_AUTHENTICATION")
    end = next((i for i, byte in enumerate(field) if byte in (0, 32)), None)
    require(end is not None and all(byte in (0, 32) for byte in field[end:]),
            label + " terminator differs", "ARCHIVE_AUTHENTICATION")
    digits = field[:end].strip(b" ")
    require(digits and all(48 <= byte <= 55 for byte in digits),
            label + " is not octal", "ARCHIVE_AUTHENTICATION")
    return int(digits, 8)


def _normalized_archive_path(archive_path: str) -> str:
    require(archive_path.startswith("python/"), "member is outside python prefix",
            "ARCHIVE_AUTHENTICATION")
    stripped = archive_path[len("python/"):]
    parts = stripped.split("/")
    require(stripped and not stripped.startswith("/") and
            all(_valid_component(part) and part.isascii() for part in parts),
            "member path is not normalized", "ARCHIVE_AUTHENTICATION")
    return "/".join(parts)


def _confined_target(path: str, target: str) -> bool:
    if not target or target.startswith("/") or "\0" in target or not target.isascii():
        return False
    components = path.split("/")[:-1]
    for part in target.split("/"):
        if part in ("", "."):
            return False
        if part == "..":
            if not components:
                return False
            components.pop()
        else:
            components.append(part)
    return bool(components)


def decode_single_gzip(raw: bytes, policy: ArchivePolicy) -> bytes:
    require(len(raw) == policy.compressed_bytes and sha256_bytes(raw) == policy.compressed_sha256,
            "compressed archive identity differs", "ARCHIVE_AUTHENTICATION")
    require(len(raw) >= 18 and raw[:10] == b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff",
            "gzip header differs", "ARCHIVE_AUTHENTICATION")
    decoder = zlib.decompressobj(-zlib.MAX_WBITS)
    try:
        stream = decoder.decompress(raw[10:-8], policy.uncompressed_bytes + 1) + decoder.flush()
    except zlib.error as exc:
        raise RecoveryError("ARCHIVE_AUTHENTICATION", "invalid DEFLATE stream") from exc
    require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
            "gzip is not exactly one member", "ARCHIVE_AUTHENTICATION")
    crc, size = struct.unpack("<II", raw[-8:])
    require(len(stream) == policy.uncompressed_bytes and sha256_bytes(stream) == policy.uncompressed_sha256,
            "uncompressed archive identity differs", "ARCHIVE_AUTHENTICATION")
    require(zlib.crc32(stream) & 0xFFFFFFFF == crc and len(stream) & 0xFFFFFFFF == size,
            "gzip trailer differs", "ARCHIVE_AUTHENTICATION")
    return stream


def extract_three_members(raw: bytes, policy: ArchivePolicy) -> Dict[str, bytes]:
    """Scan every raw-ustar header and retain only the exact three selected values."""
    stream = decode_single_gzip(raw, policy)
    selected: Dict[str, bytes] = {}
    seen: Dict[str, str] = {}
    offset = regular_count = symlink_count = total_bytes = member_count = 0
    while True:
        require(offset + 512 <= len(stream), "tar end is missing", "ARCHIVE_AUTHENTICATION")
        header = stream[offset:offset + 512]
        if header == b"\0" * 512:
            require(offset + 1024 <= len(stream) and stream[offset + 512:offset + 1024] == b"\0" * 512,
                    "tar requires two zero blocks", "ARCHIVE_AUTHENTICATION")
            require(stream[offset + 1024:] == b"\0" * (len(stream) - offset - 1024),
                    "tar trailing bytes differ", "ARCHIVE_AUTHENTICATION")
            break
        member_count += 1
        require(member_count <= policy.max_members, "too many members", "ARCHIVE_AUTHENTICATION")
        require(header[257:263] == b"ustar\0" and header[263:265] == b"00",
                "archive is not raw ustar", "ARCHIVE_AUTHENTICATION")
        kind = header[156:157]
        require(kind in (b"0", b"2"), "unsupported member type", "ARCHIVE_AUTHENTICATION")
        name = _cstring(header[:100], "name", allow_full_width=True, ignore_tail=True)
        prefix = _cstring(header[345:500], "prefix", allow_empty=True, allow_full_width=True)
        archive_path = prefix + "/" + name if prefix else name
        normalized_path = _normalized_archive_path(archive_path)
        require(normalized_path not in seen, "duplicate member", "ARCHIVE_AUTHENTICATION")
        seen[normalized_path] = "regular_file" if kind == b"0" else "symbolic_link"
        mode = _octal(header[100:108], "mode")
        size = _octal(header[124:136], "size")
        checksum = _octal(header[148:156], "checksum")
        check = bytearray(header)
        check[148:156] = b"        "
        require(sum(check) == checksum, "tar checksum differs", "ARCHIVE_AUTHENTICATION")
        offset += 512
        if kind == b"0":
            regular_count += 1
            require(header[157:257] == b"\0" * 100 and size <= policy.max_file_bytes,
                    "regular member policy differs", "ARCHIVE_AUTHENTICATION")
            padded = (size + 511) // 512 * 512
            require(offset + padded <= len(stream) and
                    stream[offset + size:offset + padded] == b"\0" * (padded - size),
                    "member payload or padding differs", "ARCHIVE_AUTHENTICATION")
            total_bytes += size
            require(total_bytes <= policy.max_total_bytes, "archive payload limit exceeded", "ARCHIVE_AUTHENTICATION")
            if archive_path in policy.selected:
                binding = policy.selected[archive_path]
                data = stream[offset:offset + size]
                require(mode == int(binding["archive_mode"], 8) and
                        size == binding["restored_bytes"] and
                        sha256_bytes(data) == binding["restored_sha256"],
                        "selected member identity differs", "ARCHIVE_AUTHENTICATION")
                selected[archive_path] = data
            offset += padded
        else:
            symlink_count += 1
            target = _cstring(header[157:257], "linkname")
            require(size == 0 and _confined_target(normalized_path, target),
                    "symlink member differs", "ARCHIVE_AUTHENTICATION")
    require((member_count, regular_count, symlink_count) ==
            (policy.member_count, policy.regular_count, policy.symlink_count),
            "archive counts differ", "ARCHIVE_AUTHENTICATION")
    for path in seen:
        parts = path.split("/")
        for index in range(1, len(parts)):
            require("/".join(parts[:index]) not in seen,
                    "payload member is an ancestor of another", "ARCHIVE_AUTHENTICATION")
    require(set(selected) == set(policy.selected) and len(selected) == 3,
            "exact selected members are absent", "ARCHIVE_AUTHENTICATION")
    return selected


def enumerate_tree(root_fd: int, max_file_bytes: int = 134217728) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []

    def visit(directory_fd: int, prefix: str) -> None:
        try:
            names = sorted(os.listdir(directory_fd), key=lambda item: item.encode("ascii"))
        except (UnicodeEncodeError, OSError) as exc:
            raise RecoveryError("PRECONDITION_DRIFT", "cannot enumerate governed tree") from exc
        for name in names:
            require(_valid_component(name) and name.isascii(), "invalid tree name", "PRECONDITION_DRIFT")
            path = prefix + "/" + name if prefix else name
            observed = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if stat.S_ISDIR(observed.st_mode):
                result.append({"mode": "%04o" % stat.S_IMODE(observed.st_mode), "path": path, "type": "directory"})
                child = _open_dir_at(directory_fd, name)
                try:
                    visit(child, path)
                finally:
                    os.close(child)
            elif stat.S_ISREG(observed.st_mode):
                raw, final = _read_regular_at(directory_fd, name, max_file_bytes)
                result.append({"bytes": len(raw), "mode": "%04o" % stat.S_IMODE(final.st_mode),
                               "path": path, "sha256": sha256_bytes(raw), "type": "regular_file"})
            elif stat.S_ISLNK(observed.st_mode):
                result.append({"path": path, "target": os.readlink(name, dir_fd=directory_fd),
                               "type": "symbolic_link"})
            else:
                raise RecoveryError("PRECONDITION_DRIFT", "unexpected tree entry type")
    visit(root_fd, "")
    return sorted(result, key=lambda item: item["path"].encode("ascii"))


@dataclass(frozen=True)
class RecoveryConfig:
    archive_path: str
    runtime_root: str
    manifest_entries: Sequence[Mapping[str, Any]]
    archive_policy: ArchivePolicy
    changed: Mapping[str, Mapping[str, Any]]
    extra_directory: str
    extra_file: str
    extra_file_binding: Mapping[str, Any]
    authority_pending: str
    authority_final: str
    success_pending: str
    success_final: str
    failure_pending: str
    failure_final: str
    staging_root: str
    quarantine_root: str
    marker: Mapping[str, Any]
    execution_authorized: bool = False


def parse_production_cli(argv: Sequence[str]) -> str:
    require(len(argv) == len(EXPECTED_CLI) + len(EXECUTION_CLI_SUFFIX) + 1,
            "production CLI length differs")
    require(tuple(argv[:len(EXPECTED_CLI)]) == EXPECTED_CLI,
            "production CLI governance bindings differ")
    suffix = tuple(argv[len(EXPECTED_CLI):-1])
    digest = argv[-1]
    require(suffix == EXECUTION_CLI_SUFFIX and _valid_sha256(digest),
            "production CLI execution authorization differs")
    return digest


def _read_bound_path(root_fd: int, relative: str, expected_sha256: str,
                     limit: int = 64 * 1024 * 1024) -> bytes:
    parent, name = _walk_parent(root_fd, relative)
    try:
        raw, observed = _read_regular_at(parent, name, limit)
        require(stat.S_IMODE(observed.st_mode) in (0o600, 0o644) and
                sha256_bytes(raw) == expected_sha256,
                "production binding differs: " + relative)
        return raw
    finally:
        os.close(parent)


def authenticate_production_configuration(root_fd: int, argv: Sequence[str]) -> RecoveryConfig:
    """Authenticate the exact dormant production adapter without running recovery."""
    parse_production_cli(argv)
    evidence = {key: _read_bound_path(root_fd, path, digest)
                for key, (path, digest) in PRODUCTION_BINDINGS.items()}
    acceptance = json.loads(evidence["acceptance"].decode("ascii"))
    require(acceptance == {
        "accepted_authority": {
            "allocation": False, "database_private_feature_outcome_or_historical_access": False,
            "deployment": False, "identity_successor_execution": False, "implementation": True,
            "independent_exact_hash_implementation_review": True, "network_or_package_operation": False,
            "orders": False, "runtime_recovery_execution": False, "selection_or_calibration": False,
            "synthetic_adversarial_testing": True, "trades": False},
        "accepted_composite": {
            "v1_sha256": PRODUCTION_BINDINGS["v1"][1], "v2_sha256": PRODUCTION_BINDINGS["v2"][1],
            "v3_sha256": PRODUCTION_BINDINGS["v3"][1], "v4_sha256": COMPOSITE_V4_SHA256},
        "accepted_review_sha256": COMPOSITE_REVIEW_SHA256,
        "artifact": "PMO1_phase_A_runtime_recovery_and_identity_successor_v4_owner_acceptance",
        "owner_profile_id": "pilot_project_owner_personal_fund", "schema_version": "1.0",
        "status": "accepted_for_implementation_synthetic_testing_and_independent_review_only"},
        "owner acceptance semantics differ")
    review = json.loads(evidence["composite_review"].decode("ascii"))
    require(review.get("findings") == [] and review.get("severity_counts") ==
            {"P0": 0, "P1": 0, "P2": 0, "P3": 0} and
            review.get("verdict") == "pass_for_owner_acceptance_of_implementation_only",
            "composite review is not clean")
    manifest = parse_canonical_json(evidence["manifest"])
    require(manifest.get("artifact") == "PMO1_phase_A_runtime_construction_v7_tree_manifest" and
            manifest.get("schema_version") == "1.0" and
            manifest.get("run_id") == "pilot-project_owner-pmo1-runtime-construction-v7-001" and
            manifest.get("destination_root") == "services/api/.fund-runtime/cpython-3.13.12" and
            manifest.get("archive_sha256") ==
            "740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37" and
            type(manifest.get("entries")) is list and len(manifest["entries"]) == 2051 and
            manifest["entries"] == sorted(manifest["entries"], key=lambda item: item["path"].encode("ascii")),
            "sealed manifest semantics differ")
    selected = {binding["archive_member"]: binding for binding in PRODUCTION_CHANGED.values()}
    policy = ArchivePolicy(
        compressed_bytes=17751064,
        compressed_sha256="740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37",
        uncompressed_bytes=49554432,
        uncompressed_sha256="6874f4d88140fd5a71e301842b7f083b18bcdb5d9100711c22ab3b2c25fddfb6",
        member_count=1891, regular_count=1883, symlink_count=8, selected=selected)
    marker = {
        "artifact": "PMO1_phase_A_runtime_recovery_v1_dormant_configuration",
        "authority": "implementation_only_no_recovery_execution",
        "composite_v4_sha256": COMPOSITE_V4_SHA256,
        "owner_acceptance_sha256": ACCEPTANCE_SHA256,
        "run_id": RUN_ID, "status": "DORMANT_NOT_AUTHORIZED_FOR_EXECUTION"}
    return RecoveryConfig(
        archive_path="services/api/private/runtimes/acquisition/python-3.13.12-20260203/cpython-3.13.12+20260203-aarch64-apple-darwin-install_only.tar.gz",
        runtime_root="services/api/.fund-runtime/cpython-3.13.12", manifest_entries=manifest["entries"],
        archive_policy=policy, changed=PRODUCTION_CHANGED,
        extra_directory="lib/python3.13/__pycache__",
        extra_file="lib/python3.13/__pycache__/linecache.cpython-313.pyc",
        extra_file_binding={"bytes": 8820,
                            "sha256": "144b62ad10a92921a96606788f88ccc3952965a13a33cfce185a739eeb2466ec"},
        authority_pending="docs/fund/.PMO1-phase-A-runtime-recovery-v1-authority-consumed.json.pending",
        authority_final="docs/fund/.PMO1-phase-A-runtime-recovery-v1-authority-consumed.json",
        success_pending="docs/fund/.PMO1-phase-A-runtime-recovery-v1-success-receipt-2026-08-12.json.pending",
        success_final="docs/fund/PMO1-phase-A-runtime-recovery-v1-success-receipt-2026-08-12.json",
        failure_pending="docs/fund/.PMO1-phase-A-runtime-recovery-v1-failure-receipt-2026-08-12.json.pending",
        failure_final="docs/fund/PMO1-phase-A-runtime-recovery-v1-failure-receipt-2026-08-12.json",
        staging_root="services/api/.fund-runtime/.pmo1-runtime-recovery-v1.staging",
        quarantine_root="services/api/.fund-runtime/.pmo1-runtime-recovery-v1.quarantine", marker=marker)


def authenticate_future_execution_authorization(root_fd: int, expected_sha256: str,
                                                config: RecoveryConfig) -> RecoveryConfig:
    """Authenticate a future one-run owner grant bound to this exact implementation."""
    raw = _read_bound_path(root_fd, FUTURE_EXECUTION_AUTHORIZATION_REL, expected_sha256)
    authorization = parse_canonical_json(raw)
    exact = {"accepted_authority", "artifact", "clean_implementation_review", "governing_acceptance_sha256",
             "implementation_files", "nonce", "run_id", "schema_version", "status", "trust_model"}
    require(set(authorization) == exact and
            authorization["artifact"] == "PMO1_phase_A_runtime_recovery_v1_execution_authorization" and
            authorization["schema_version"] == "1.0" and authorization["run_id"] == RUN_ID and
            authorization["status"] == "AUTHORIZED_FOR_EXACTLY_ONE_RECOVERY_ATTEMPT" and
            authorization["governing_acceptance_sha256"] == ACCEPTANCE_SHA256 and
            authorization["accepted_authority"] == {
                "attempts": 1, "identity_execution": False, "investment_actions": False,
                "network_or_private_data": False, "runtime_recovery_execution": True} and
            authorization["trust_model"] == TRUST_MODEL and
            isinstance(authorization["nonce"], str) and _valid_sha256(authorization["nonce"]),
            "future execution authorization semantics differ")
    implementation = authorization["implementation_files"]
    require(type(implementation) is dict and set(implementation) == {SCRIPT_REL, TEST_REL},
            "future authorization implementation paths differ")
    for relative in (SCRIPT_REL, TEST_REL):
        require(_valid_sha256(implementation[relative]), "future authorization implementation hash differs")
        _read_bound_path(root_fd, relative, implementation[relative])
    review_binding = authorization["clean_implementation_review"]
    require(type(review_binding) is dict and set(review_binding) == {"path", "sha256"} and
            review_binding["path"] == FUTURE_CLEAN_REVIEW_REL and _valid_sha256(review_binding["sha256"]),
            "future clean-review binding differs")
    review_raw = _read_bound_path(root_fd, FUTURE_CLEAN_REVIEW_REL, review_binding["sha256"])
    review = parse_canonical_json(review_raw)
    require(review.get("artifact") == "PMO1_phase_A_runtime_recovery_v1_remediation_4_independent_review" and
            review.get("findings") == [] and review.get("severity_counts") ==
            {"P0": 0, "P1": 0, "P2": 0, "P3": 0} and
            review.get("reviewed_files") == implementation and
            review.get("verdict") == "pass_for_future_execution_authorization" and
            review.get("reviewer") == {"identity": "independent_codex_reviewer",
                                       "independent_from_implementation": True,
                                       "no_files_modified": True, "runtime_executed": False},
            "future implementation review is not exact and clean")
    return RecoveryConfig(**{**config.__dict__, "execution_authorized": True,
                             "marker": {**config.marker,
                                        "execution_authorization_sha256": expected_sha256,
                                        "implementation_files": implementation,
                                        "nonce": authorization["nonce"],
                                        "status": "CONSUMED"}})


STAGE_NAMES = ("01-init.pyc", "02-aliases.pyc", "03-utf-8.pyc")
TERMINAL_CODES = {"ARCHIVE_AUTHENTICATION", "EVIDENCE_CONFLICT", "INTERRUPTED_AFTER_AUTHORITY",
                  "POSTCONDITION_AUTHENTICATION", "PRECONDITION_DRIFT", "PUBLICATION_FAILURE",
                  "RUNTIME_MUTATION_FAILURE"}
SNAPSHOT_ERRNOS = {errno.EACCES, errno.EIO, errno.ELOOP, errno.ENAMETOOLONG,
                   errno.ENOENT, errno.ENOTDIR, getattr(errno, "ESTALE", 116)}
SNAPSHOT_ERRNO_NAMES = {errno.errorcode[value] for value in SNAPSHOT_ERRNOS if value != errno.ENOENT}
SNAPSHOT_KEYS = {"bytes", "errno_name_or_null", "exact_sorted_child_names_or_null", "lookup_result",
                 "mode_or_null", "repository_relative_path", "sequence", "sha256_or_null", "type_or_null"}


def _valid_mode(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 4 and value[0] in "01234567" and all(
        character in "01234567" for character in value)


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(character in "0123456789abcdef" for character in value)


def validate_snapshot_entry(entry: Any, sequence: int, path: str) -> None:
    require(type(entry) is dict and set(entry) == SNAPSHOT_KEYS and
            type(entry["sequence"]) is int and entry["sequence"] == sequence and
            isinstance(entry["repository_relative_path"], str) and
            entry["repository_relative_path"] == path,
            "failure snapshot identity differs")
    lookup = entry["lookup_result"]
    require(lookup in ("ABSENT", "PRESENT", "LOOKUP_ERROR"), "failure snapshot lookup differs")
    if lookup == "ABSENT":
        require(all(entry[key] is None for key in SNAPSHOT_KEYS - {
                    "lookup_result", "repository_relative_path", "sequence"}),
                "absent snapshot fields differ")
        return
    if lookup == "LOOKUP_ERROR":
        require(entry["errno_name_or_null"] in SNAPSHOT_ERRNO_NAMES and
                all(entry[key] is None for key in ("bytes", "exact_sorted_child_names_or_null",
                                                    "mode_or_null", "sha256_or_null", "type_or_null")),
                "lookup-error snapshot fields differ")
        return
    require(entry["errno_name_or_null"] is None and _valid_mode(entry["mode_or_null"]),
            "present snapshot common fields differ")
    kind = entry["type_or_null"]
    require(kind in ("regular_file", "directory", "symbolic_link"),
            "present snapshot type differs")
    if kind == "regular_file":
        require(type(entry["bytes"]) is int and 0 <= entry["bytes"] <= 134217728 and
                _valid_sha256(entry["sha256_or_null"]) and
                entry["exact_sorted_child_names_or_null"] is None,
                "regular snapshot fields differ")
    elif kind == "directory":
        children = entry["exact_sorted_child_names_or_null"]
        require(entry["bytes"] is None and entry["sha256_or_null"] is None and
                type(children) is list and
                all(isinstance(name, str) and name.isascii() and _valid_component(name) for name in children) and
                children == sorted(children, key=lambda item: item.encode("ascii")) and
                len(children) == len(set(children)) and
                len(children) <= 4096,
                "directory snapshot fields differ")
    else:
        require(entry["bytes"] is None and entry["sha256_or_null"] is None and
                entry["exact_sorted_child_names_or_null"] is None,
                "non-content snapshot fields differ")


class RecoveryEngine:
    """Descriptor-rooted recovery engine; callers own and retain ``root_fd``."""

    def __init__(self, root_fd: int, config: RecoveryConfig):
        self.root_fd = root_fd
        self.config = config
        require(len(config.changed) == 3 and len(config.archive_policy.selected) == 3,
                "recovery requires exactly three changed files")
        require(set(config.archive_policy.selected) ==
                {binding["archive_member"] for binding in config.changed.values()},
                "selected archive members differ from changed-file bindings")
        require(config.extra_file.startswith(config.extra_directory + "/") and
                "/" not in config.extra_file[len(config.extra_directory) + 1:],
                "extra file is not the sole direct child binding")
        self._rename_syscall = _load_darwin_renameatx_np()

    def _checkpoint(self, label: str) -> None:
        """Synthetic fault-injection boundary; production implementation is inert."""
        del label

    def _sync(self, fd: int, label: str) -> None:
        self._checkpoint(label + ".before")
        os.fsync(fd)
        self._checkpoint(label + ".after")

    def _parent(self, path: str) -> Tuple[int, str]:
        return _walk_parent(self.root_fd, path)

    def _optional_regular(self, path: str, limit: int = 4 * 1024 * 1024) -> Optional[Tuple[bytes, os.stat_result]]:
        parent, name = self._parent(path)
        try:
            try:
                return _read_regular_at(parent, name, limit)
            except FileNotFoundError:
                return None
        finally:
            os.close(parent)

    def _exists(self, path: str) -> bool:
        parent, name = self._parent(path)
        try:
            try:
                os.stat(name, dir_fd=parent, follow_symlinks=False)
                return True
            except FileNotFoundError:
                return False
        finally:
            os.close(parent)

    def _publish(self, pending_path: str, final_path: str, value: Mapping[str, Any],
                 label: str = "terminal_publication") -> str:
        pending_parent, pending = self._parent(pending_path)
        final_parent, final = self._parent(final_path)
        try:
            require(os.fstat(pending_parent).st_ino == os.fstat(final_parent).st_ino and
                    os.fstat(pending_parent).st_dev == os.fstat(final_parent).st_dev,
                    "publication parents differ", "PUBLICATION_FAILURE")
            raw = canonical_json(value)
            fd = os.open(pending, os.O_RDWR | os.O_CREAT | os.O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                         0o600, dir_fd=pending_parent)
            try:
                _write_all(fd, raw)
                self._sync(fd, label + ".pending_file_fsync")
                observed = _read_all(fd, len(raw))
                st = os.fstat(fd)
                require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and observed == raw,
                        "pending publication differs", "PUBLICATION_FAILURE")
                os.link(pending, final, src_dir_fd=pending_parent, dst_dir_fd=final_parent,
                        follow_symlinks=False)
                self._sync(final_parent, label + ".final_parent_fsync")
                os.unlink(pending, dir_fd=pending_parent)
                self._sync(pending_parent, label + ".pending_unlink_parent_fsync")
            finally:
                os.close(fd)
            return sha256_bytes(raw)
        finally:
            os.close(pending_parent)
            os.close(final_parent)

    def _promote_or_clean(self, pending_path: str, final_path: str,
                          expected: Optional[bytes], promote: bool) -> Optional[bytes]:
        pending_parent, pending = self._parent(pending_path)
        final_parent, final = self._parent(final_path)
        try:
            try:
                pending_raw, pending_st = _read_regular_at(pending_parent, pending, 4 * 1024 * 1024)
            except FileNotFoundError:
                return None
            require(stat.S_IMODE(pending_st.st_mode) == 0o600, "pending mode differs")
            if expected is not None:
                require(pending_raw == expected, "pending bytes differ")
            try:
                final_raw, final_st = _read_regular_at(final_parent, final, 4 * 1024 * 1024)
            except FileNotFoundError:
                if promote:
                    os.link(pending, final, src_dir_fd=pending_parent, dst_dir_fd=final_parent,
                            follow_symlinks=False)
                    os.fsync(final_parent)
                else:
                    os.unlink(pending, dir_fd=pending_parent)
                    os.fsync(pending_parent)
                    return pending_raw
            else:
                require(pending_raw == final_raw and
                        (pending_st.st_dev, pending_st.st_ino) == (final_st.st_dev, final_st.st_ino),
                        "pending and final are not the same hard link")
            os.unlink(pending, dir_fd=pending_parent)
            os.fsync(pending_parent)
            return pending_raw
        finally:
            os.close(pending_parent)
            os.close(final_parent)

    def _marker_sha(self) -> str:
        return sha256_bytes(canonical_json(self.config.marker))

    def _validate_receipt(self, raw: bytes, success: bool) -> Dict[str, Any]:
        value = parse_canonical_json(raw)
        expected_common = {"artifact", "authority", "marker_sha256", "run_id", "status"}
        require(value.get("run_id") == RUN_ID and value.get("marker_sha256") == self._marker_sha(),
                "terminal receipt binding differs")
        require(value.get("status") == ("RECOVERY_COMPLETE" if success else "FAILED"),
                "terminal status differs")
        if success:
            require(set(value) == expected_common | {"quarantine_manifest", "runtime_manifest",
                                                      "runtime_tree_manifest_sha256", "staging_absent"} and
                    value.get("artifact") == "PMO1_phase_A_runtime_recovery_v1_success_receipt" and
                    value.get("authority") == "runtime_recovery_only_no_runtime_execution_data_or_investment_action",
                    "success artifact differs")
            require(value["runtime_tree_manifest_sha256"] == MANIFEST_SHA256,
                    "success canonical runtime-tree manifest binding differs")
            expected_manifest = list(self.config.manifest_entries)
            require(value["runtime_manifest"] == {
                        "entries": len(expected_manifest),
                        "sha256": sha256_bytes(canonical_json(expected_manifest)),
                    } and value["staging_absent"] is True,
                    "success postcondition binding differs")
            require(not self._exists(self.config.staging_root) and
                    self._runtime_entries() == expected_manifest and
                    value["quarantine_manifest"] == self._expected_quarantine_manifest() and
                    value["quarantine_manifest"] == self._quarantine_manifest(),
                    "success retained state differs")
        else:
            require(set(value) == expected_common | {"error_code", "ordered_path_snapshot"} and
                    value.get("artifact") == "PMO1_phase_A_runtime_recovery_v1_failure_receipt" and
                    value.get("authority") == "terminal_evidence_only_no_runtime_mutation" and
                    value.get("error_code") in TERMINAL_CODES, "failure artifact differs")
            snapshots = value["ordered_path_snapshot"]
            paths = self._snapshot_paths()
            require(type(snapshots) is list and len(snapshots) == len(paths), "failure snapshot length differs")
            for index, (entry, path) in enumerate(zip(snapshots, paths), 1):
                validate_snapshot_entry(entry, index, path)
        return value

    def _resolve_state(self) -> str:
        marker_raw = canonical_json(self.config.marker)
        marker = self._optional_regular(self.config.authority_final)
        if marker is None:
            pending = self._optional_regular(self.config.authority_pending)
            if pending is not None:
                require(pending[0] == marker_raw and stat.S_IMODE(pending[1].st_mode) == 0o600,
                        "fresh authority pending differs")
                self._promote_or_clean(self.config.authority_pending, self.config.authority_final,
                                       marker_raw, promote=False)
            for path in (self.config.success_pending, self.config.success_final,
                         self.config.failure_pending, self.config.failure_final,
                         self.config.staging_root, self.config.quarantine_root):
                require(not self._exists(path), "unrelated fresh-start governed state exists")
            return "FRESH"
        require(marker[0] == marker_raw and stat.S_IMODE(marker[1].st_mode) == 0o600,
                "authority marker differs")
        self._promote_or_clean(self.config.authority_pending, self.config.authority_final,
                               marker_raw, promote=False)

        success_final = self._optional_regular(self.config.success_final)
        failure_final = self._optional_regular(self.config.failure_final)
        success_pending = self._optional_regular(self.config.success_pending)
        failure_pending = self._optional_regular(self.config.failure_pending)
        require(not ((success_final or success_pending) and (failure_final or failure_pending)),
                "contradictory terminals")
        if success_final:
            require(stat.S_IMODE(success_final[1].st_mode) == 0o600, "success final mode differs")
            self._validate_receipt(success_final[0], True)
            self._promote_or_clean(self.config.success_pending, self.config.success_final,
                                   success_final[0], promote=False)
            return "TERMINAL"
        if failure_final:
            require(stat.S_IMODE(failure_final[1].st_mode) == 0o600, "failure final mode differs")
            self._validate_receipt(failure_final[0], False)
            self._promote_or_clean(self.config.failure_pending, self.config.failure_final,
                                   failure_final[0], promote=False)
            return "TERMINAL"
        if success_pending:
            require(stat.S_IMODE(success_pending[1].st_mode) == 0o600, "success pending mode differs")
            self._validate_receipt(success_pending[0], True)
            self._promote_or_clean(self.config.success_pending, self.config.success_final,
                                   success_pending[0], promote=True)
            return "TERMINAL"
        if failure_pending:
            require(stat.S_IMODE(failure_pending[1].st_mode) == 0o600, "failure pending mode differs")
            self._validate_receipt(failure_pending[0], False)
            self._promote_or_clean(self.config.failure_pending, self.config.failure_final,
                                   failure_pending[0], promote=True)
            return "TERMINAL"
        self._publish_failure("INTERRUPTED_AFTER_AUTHORITY")
        return "TERMINAL"

    def _runtime_entries(self) -> List[Dict[str, Any]]:
        parent, name = self._parent(self.config.runtime_root)
        try:
            fd = _open_dir_at(parent, name)
            try:
                return enumerate_tree(fd)
            finally:
                os.close(fd)
        finally:
            os.close(parent)

    def _expected_drift(self) -> List[Dict[str, Any]]:
        values = {entry["path"]: dict(entry) for entry in self.config.manifest_entries}
        for path, binding in self.config.changed.items():
            values[path] = {"bytes": binding["current_bytes"], "mode": binding["current_mode"],
                            "path": path, "sha256": binding["current_sha256"], "type": "regular_file"}
        directory_binding = {"mode": "0755", "path": self.config.extra_directory, "type": "directory"}
        file_binding = {"bytes": self.config.extra_file_binding["bytes"], "mode": "0644",
                        "path": self.config.extra_file,
                        "sha256": self.config.extra_file_binding["sha256"], "type": "regular_file"}
        values[self.config.extra_directory] = directory_binding
        values[self.config.extra_file] = file_binding
        return sorted(values.values(), key=lambda item: item["path"].encode("ascii"))

    def _runtime_path(self, relative: str) -> str:
        _components(relative)
        return self.config.runtime_root + "/" + relative

    def _authenticate_precondition(self) -> None:
        require(self._runtime_entries() == self._expected_drift(),
                "runtime differs beyond exact five-entry drift", "PRECONDITION_DRIFT")

    def _extract_archive(self) -> Dict[str, bytes]:
        parent, name = self._parent(self.config.archive_path)
        try:
            fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=parent)
            try:
                before = os.fstat(fd)
                require(stat.S_ISREG(before.st_mode) and before.st_size == self.config.archive_policy.compressed_bytes,
                        "archive descriptor identity differs", "ARCHIVE_AUTHENTICATION")
                raw = _read_all(fd, before.st_size)
                after = os.fstat(fd)
                require((before.st_dev, before.st_ino, before.st_size) ==
                        (after.st_dev, after.st_ino, after.st_size),
                        "archive descriptor changed", "ARCHIVE_AUTHENTICATION")
                # Parsing occurs while the authenticated source descriptor remains
                # retained; no pathname reopen is possible inside the parser.
                return extract_three_members(raw, self.config.archive_policy)
            finally:
                os.close(fd)
        finally:
            os.close(parent)

    def _mkdir(self, path: str, mode: int, label: str) -> int:
        parent, name = self._parent(path)
        try:
            os.mkdir(name, mode, dir_fd=parent)
            self._sync(parent, label + ".parent_fsync")
            fd = _open_dir_at(parent, name)
            os.fchmod(fd, mode)
            return fd
        finally:
            os.close(parent)

    def _stage(self, selected: Mapping[str, bytes]) -> None:
        staging_fd = self._mkdir(self.config.staging_root, 0o700, "stage.mkdir")
        try:
            ordered = sorted(self.config.changed.items())
            for stage_name, (_, binding) in zip(STAGE_NAMES, ordered):
                data = selected[binding["archive_member"]]
                fd = os.open(stage_name, os.O_RDWR | os.O_CREAT | os.O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                             0o600, dir_fd=staging_fd)
                try:
                    _write_all(fd, data, "RUNTIME_MUTATION_FAILURE")
                    os.fchmod(fd, 0o644)
                    self._sync(fd, "stage.%s.file_fsync" % stage_name)
                    observed = _read_all(fd, len(data))
                    require(observed == data and sha256_bytes(observed) == binding["restored_sha256"],
                            "staged replacement differs", "RUNTIME_MUTATION_FAILURE")
                finally:
                    os.close(fd)
            self._sync(staging_fd, "stage.directory_fsync")
        finally:
            os.close(staging_fd)

    def _bind_runtime_regular(self, relative: str, binding: Mapping[str, Any]) -> Tuple[int, str, int]:
        parent, name = self._parent(self._runtime_path(relative))
        try:
            try:
                fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=parent)
                observed = os.fstat(fd)
                raw = _read_all(fd, binding["current_bytes"])
                require(stat.S_IMODE(observed.st_mode) == int(binding["current_mode"], 8) and
                        stat.S_ISREG(observed.st_mode) and
                        len(raw) == binding["current_bytes"] and
                        sha256_bytes(raw) == binding["current_sha256"],
                        "changed runtime file differs before rename", "RUNTIME_MUTATION_FAILURE")
                return parent, name, fd
            except (OSError, RecoveryError) as exc:
                if "fd" in locals():
                    os.close(fd)
                if isinstance(exc, RecoveryError) and exc.code == "RUNTIME_MUTATION_FAILURE":
                    raise
                raise RecoveryError("RUNTIME_MUTATION_FAILURE",
                                    "changed runtime file cannot be bound") from exc
        except Exception:
            os.close(parent)
            raise

    def _bind_staged_regular(self, staging_fd: int, stage_name: str,
                             binding: Mapping[str, Any]) -> int:
        fd = os.open(stage_name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=staging_fd)
        try:
            observed = os.fstat(fd)
            raw = _read_all(fd, binding["restored_bytes"])
            require(stat.S_ISREG(observed.st_mode) and stat.S_IMODE(observed.st_mode) == 0o644 and
                    len(raw) == binding["restored_bytes"] and sha256_bytes(raw) == binding["restored_sha256"],
                    "staged file differs before rename", "RUNTIME_MUTATION_FAILURE")
            return fd
        except Exception:
            os.close(fd)
            raise

    def _rename_bound(self, label: str, source_parent: int, source_name: str,
                      destination_parent: int, destination_name: str,
                      retained_fd: int, expected_kind: str) -> None:
        self._checkpoint(label + ".before")
        # Under the explicit trusted-owner/no-concurrent-writer model, these are
        # the final source checks. There is deliberately no Python callback between
        # the retained-fd/lstat equality check and renameatx_np(RENAME_EXCL).
        syscall = self._rename_syscall
        source_raw = source_name.encode("ascii")
        destination_raw = destination_name.encode("ascii")
        ctypes.set_errno(0)
        retained = os.fstat(retained_fd)
        observed = os.stat(source_name, dir_fd=source_parent, follow_symlinks=False)
        kind_ok = stat.S_ISREG(observed.st_mode) if expected_kind == "regular_file" else stat.S_ISDIR(observed.st_mode)
        if not kind_ok or (observed.st_dev, observed.st_ino) != (retained.st_dev, retained.st_ino):
            raise RecoveryError("RUNTIME_MUTATION_FAILURE",
                                "authenticated inode changed immediately before rename")
        result = syscall(source_parent, source_raw, destination_parent, destination_raw, RENAME_EXCL)
        if result != 0:
            number = ctypes.get_errno()
            raise RecoveryError("RUNTIME_MUTATION_FAILURE",
                                "renameatx_np(RENAME_EXCL) failed: %s" %
                                errno.errorcode.get(number, "UNKNOWN"))
        self._checkpoint(label + ".after")

    def _bind_extra_directory(self) -> Tuple[int, str, int]:
        parent, name = self._parent(self._runtime_path(self.config.extra_directory))
        try:
            try:
                observed = os.stat(name, dir_fd=parent, follow_symlinks=False)
                require(stat.S_ISDIR(observed.st_mode) and stat.S_IMODE(observed.st_mode) == 0o755,
                        "extra directory differs before rename", "RUNTIME_MUTATION_FAILURE")
                directory_fd = _open_dir_at(parent, name)
                try:
                    child_name = self.config.extra_file.rsplit("/", 1)[-1]
                    require(os.listdir(directory_fd) == [child_name],
                            "extra directory children differ before rename", "RUNTIME_MUTATION_FAILURE")
                    raw, child = _read_regular_at(directory_fd, child_name, self.config.extra_file_binding["bytes"])
                    require(stat.S_IMODE(child.st_mode) == 0o644 and
                            len(raw) == self.config.extra_file_binding["bytes"] and
                            sha256_bytes(raw) == self.config.extra_file_binding["sha256"],
                            "extra file differs before rename", "RUNTIME_MUTATION_FAILURE")
                    return parent, name, directory_fd
                except Exception:
                    os.close(directory_fd)
                    raise
            except (OSError, RecoveryError) as exc:
                if isinstance(exc, RecoveryError) and exc.code == "RUNTIME_MUTATION_FAILURE":
                    raise
                raise RecoveryError("RUNTIME_MUTATION_FAILURE",
                                    "extra directory cannot be reauthenticated") from exc
        finally:
            if sys.exc_info()[0] is not None:
                os.close(parent)

    def _mutate(self) -> None:
        quarantine_fd = self._mkdir(self.config.quarantine_root, 0o700, "mutate.quarantine_mkdir")
        try:
            os.mkdir("changed", 0o700, dir_fd=quarantine_fd)
            os.mkdir("extra-pycache", 0o700, dir_fd=quarantine_fd)
            changed_q = _open_dir_at(quarantine_fd, "changed")
            extra_q = _open_dir_at(quarantine_fd, "extra-pycache")
            staging_parent, staging_name = self._parent(self.config.staging_root)
            staging_fd = _open_dir_at(staging_parent, staging_name)
            os.close(staging_parent)
            try:
                extra_parent, extra_name, extra_bound = self._bind_extra_directory()
                try:
                    self._rename_bound("mutate.rename_extra", extra_parent, extra_name,
                                       extra_q, "__pycache__", extra_bound, "directory")
                    self._sync(extra_parent, "mutate.extra_runtime_parent_fsync")
                    self._sync(extra_q, "mutate.extra_quarantine_fsync")
                finally:
                    os.close(extra_bound)
                    os.close(extra_parent)
                for index, (stage_name, (runtime_path, binding)) in enumerate(
                        zip(STAGE_NAMES, sorted(self.config.changed.items())), 1):
                    runtime_parent, runtime_name, runtime_bound = self._bind_runtime_regular(runtime_path, binding)
                    try:
                        staged_bound = self._bind_staged_regular(staging_fd, stage_name, binding)
                        try:
                            prefix = "mutate.changed_%d" % index
                            self._rename_bound(prefix + ".rename_current", runtime_parent, runtime_name,
                                               changed_q, stage_name, runtime_bound, "regular_file")
                            self._sync(runtime_parent, prefix + ".runtime_parent_after_displace_fsync")
                            self._sync(changed_q, prefix + ".quarantine_after_displace_fsync")
                            self._rename_bound(prefix + ".rename_replacement", staging_fd, stage_name,
                                               runtime_parent, runtime_name, staged_bound, "regular_file")
                            self._sync(staging_fd, prefix + ".staging_after_replace_fsync")
                            self._sync(runtime_parent, prefix + ".runtime_parent_after_replace_fsync")
                        finally:
                            os.close(staged_bound)
                    finally:
                        os.close(runtime_bound)
                        os.close(runtime_parent)
                self._sync(changed_q, "mutate.changed_quarantine_final_fsync")
                self._sync(extra_q, "mutate.extra_quarantine_final_fsync")
                self._sync(quarantine_fd, "mutate.quarantine_final_fsync")
            finally:
                os.close(staging_fd)
                os.close(changed_q)
                os.close(extra_q)
        finally:
            os.close(quarantine_fd)
        staging_parent, staging_name = self._parent(self.config.staging_root)
        try:
            self._checkpoint("mutate.staging_rmdir.before")
            os.rmdir(staging_name, dir_fd=staging_parent)
            self._checkpoint("mutate.staging_rmdir.after")
            self._sync(staging_parent, "mutate.staging_parent_final_fsync")
        finally:
            os.close(staging_parent)

    def _quarantine_manifest(self) -> List[Dict[str, Any]]:
        parent, name = self._parent(self.config.quarantine_root)
        try:
            fd = _open_dir_at(parent, name)
            try:
                return enumerate_tree(fd)
            finally:
                os.close(fd)
        finally:
            os.close(parent)

    def _expected_quarantine_manifest(self) -> List[Dict[str, Any]]:
        values: List[Dict[str, Any]] = [
            {"mode": "0700", "path": "changed", "type": "directory"},
            {"mode": "0700", "path": "extra-pycache", "type": "directory"},
            {"mode": "0755", "path": "extra-pycache/__pycache__", "type": "directory"},
            {"bytes": self.config.extra_file_binding["bytes"], "mode": "0644",
             "path": "extra-pycache/__pycache__/" + self.config.extra_file.rsplit("/", 1)[-1],
             "sha256": self.config.extra_file_binding["sha256"], "type": "regular_file"},
        ]
        for stage_name, (_, binding) in zip(STAGE_NAMES, sorted(self.config.changed.items())):
            values.append({"bytes": binding["current_bytes"], "mode": binding["current_mode"],
                           "path": "changed/" + stage_name, "sha256": binding["current_sha256"],
                           "type": "regular_file"})
        return sorted(values, key=lambda item: item["path"].encode("ascii"))

    def _success_receipt(self) -> Dict[str, Any]:
        manifest = list(self.config.manifest_entries)
        quarantine_manifest = self._quarantine_manifest()
        require(quarantine_manifest == self._expected_quarantine_manifest(),
                "quarantine retained state differs", "POSTCONDITION_AUTHENTICATION")
        return {
            "artifact": "PMO1_phase_A_runtime_recovery_v1_success_receipt",
            "authority": "runtime_recovery_only_no_runtime_execution_data_or_investment_action",
            "marker_sha256": self._marker_sha(),
            "quarantine_manifest": quarantine_manifest,
            "run_id": RUN_ID,
            "runtime_manifest": {"entries": len(manifest), "sha256": sha256_bytes(canonical_json(manifest))},
            "runtime_tree_manifest_sha256": MANIFEST_SHA256,
            "staging_absent": not self._exists(self.config.staging_root),
            "status": "RECOVERY_COMPLETE",
        }

    def _snapshot_paths(self) -> List[str]:
        changed_paths = [self.config.quarantine_root + "/changed/" + name for name in STAGE_NAMES]
        extra_q = self.config.quarantine_root + "/extra-pycache/__pycache__"
        return [self.config.authority_pending, self.config.authority_final,
                self.config.success_pending, self.config.success_final,
                self.config.failure_pending, self.config.failure_final,
                self.config.staging_root] + [self.config.staging_root + "/" + n for n in STAGE_NAMES] + [
                self.config.quarantine_root, self.config.quarantine_root + "/changed"] + changed_paths + [
                self.config.quarantine_root + "/extra-pycache", extra_q,
                extra_q + "/" + self.config.extra_file.rsplit("/", 1)[-1],
                self.config.runtime_root] + [self._runtime_path(path) for path in sorted(self.config.changed)] + [
                self._runtime_path(self.config.extra_directory), self._runtime_path(self.config.extra_file)]

    def _observe(self, sequence: int, path: str) -> Dict[str, Any]:
        base = {"bytes": None, "errno_name_or_null": None, "exact_sorted_child_names_or_null": None,
                "lookup_result": "ABSENT", "mode_or_null": None, "repository_relative_path": path,
                "sequence": sequence, "sha256_or_null": None, "type_or_null": None}
        parent = name = None
        try:
            parent, name = self._parent(path)
            observed = os.stat(name, dir_fd=parent, follow_symlinks=False)
            base["lookup_result"] = "PRESENT"
            base["mode_or_null"] = "%04o" % stat.S_IMODE(observed.st_mode)
            if stat.S_ISREG(observed.st_mode):
                raw, _ = _read_regular_at(parent, name, 134217728)
                base.update({"bytes": len(raw), "sha256_or_null": sha256_bytes(raw),
                             "type_or_null": "regular_file"})
            elif stat.S_ISDIR(observed.st_mode):
                fd = _open_dir_at(parent, name)
                try:
                    children = sorted(os.listdir(fd), key=lambda item: item.encode("ascii"))
                finally:
                    os.close(fd)
                base.update({"exact_sorted_child_names_or_null": children, "type_or_null": "directory"})
            elif stat.S_ISLNK(observed.st_mode):
                base["type_or_null"] = "symbolic_link"
            else:
                raise RecoveryError("PUBLICATION_FAILURE", "unknown governed path type")
        except OSError as exc:
            require(exc.errno in SNAPSHOT_ERRNOS, "unknown snapshot error", "PUBLICATION_FAILURE")
            if exc.errno != errno.ENOENT:
                base.update({"errno_name_or_null": errno.errorcode[exc.errno], "lookup_result": "LOOKUP_ERROR"})
        finally:
            if parent is not None:
                os.close(parent)
        return base

    def _publish_failure(self, code: str) -> None:
        require(code in TERMINAL_CODES, "unknown terminal code")
        snapshot = [self._observe(i, path) for i, path in enumerate(self._snapshot_paths(), 1)]
        receipt = {"artifact": "PMO1_phase_A_runtime_recovery_v1_failure_receipt",
                   "authority": "terminal_evidence_only_no_runtime_mutation",
                   "error_code": code, "marker_sha256": self._marker_sha(),
                   "ordered_path_snapshot": snapshot, "run_id": RUN_ID, "status": "FAILED"}
        self._publish(self.config.failure_pending, self.config.failure_final, receipt, "failure_publication")

    def run(self) -> str:
        """Run one synthetic recovery attempt or evidence-only reentry."""
        require(self.config.execution_authorized,
                "configuration is dormant and has no recovery execution authority")
        state = self._resolve_state()
        if state == "TERMINAL":
            return state
        self._authenticate_precondition()
        selected = self._extract_archive()
        marker_published = False
        try:
            try:
                self._publish(self.config.authority_pending, self.config.authority_final, self.config.marker,
                              "authority_publication")
                marker_published = True
            except Exception:
                visible = self._optional_regular(self.config.authority_final)
                if visible is not None and visible[0] == canonical_json(self.config.marker):
                    marker_published = True
                raise
            self._stage(selected)
            self._mutate()
            require(self._runtime_entries() == list(self.config.manifest_entries),
                    "restored tree differs from sealed manifest", "POSTCONDITION_AUTHENTICATION")
            receipt = self._success_receipt()
            require(receipt["staging_absent"], "staging remains", "POSTCONDITION_AUTHENTICATION")
            self._publish(self.config.success_pending, self.config.success_final, receipt, "success_publication")
            return "RECOVERY_COMPLETE"
        except Exception as exc:
            if marker_published:
                code = exc.code if isinstance(exc, RecoveryError) else "RUNTIME_MUTATION_FAILURE"
                if not self._exists(self.config.success_final) and not self._exists(self.config.failure_final):
                    self._publish_failure(code if code in TERMINAL_CODES else "RUNTIME_MUTATION_FAILURE")
            raise


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    authorization_sha256 = parse_production_cli(args)
    root_fd = os.open(WORKSPACE, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY)
    try:
        config = authenticate_production_configuration(root_fd, args)
        config = authenticate_future_execution_authorization(root_fd, authorization_sha256, config)
        return 0 if RecoveryEngine(root_fd, config).run() in ("RECOVERY_COMPLETE", "TERMINAL") else 2
    finally:
        os.close(root_fd)


if __name__ == "__main__":
    try:
        main()
    except RecoveryError as exc:
        print("%s: %s" % (exc.code, exc), file=sys.stderr)
        raise SystemExit(2)
