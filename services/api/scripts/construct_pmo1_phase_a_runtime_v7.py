#!/usr/bin/env python3
"""Construct the hash-bound PMO1 Python runtime without executing it.

The module deliberately has no import-time filesystem activity.  ``main`` is the
only production entry point; the parser and constructor primitives are exposed so
the complete state machine can be tested with synthetic archives.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import stat
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


REQUEST_SHA256 = "558103fefa1dd8251736f292eaaf1bc11558a4a2da8e658f6fbc48958775e6d0"
REQUEST_REVIEW_SHA256 = "06bde317bb04dd0ca5646716fd62c7f1e091688982d5ae37a07171f9b2bc75f2"
WORKSPACE = "${PROJECT_ROOT}"
HOST_RUNTIME = "/usr/bin/python3"
HOST_RUNTIME_BYTES = 118880
HOST_RUNTIME_SHA256 = "a961f78075d8e7621ef4f5d764c64ef8a41bf66c0a98ab5cb6ca39b85ce31c93"
RUN_ID = "pilot-project_owner-pmo1-runtime-construction-v7-001"
NONCE = "75ae2d227812649731f3d67e3a30e2b8b92f3d3830940396315043003af09f95"
EXPECTED_ENV = {
    "HOME": "/var/empty",
    "LANG": "C",
    "LC_ALL": "C",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONHASHSEED": "0",
    "TZ": "UTC",
}
EXPECTED_ANCESTRY = {
    "": (16777232, 111829829),
    "services": (16777232, 111974569),
    "services/api": (16777232, 111975637),
    "services/api/app": (16777232, 111975645),
    "services/api/app/fund_policy": (16777232, 211789561),
    "services/api/scripts": (16777232, 112035537),
    "services/api/tests": (16777232, 112000844),
    "services/api/private": (16777232, 217301736),
    "services/api/private/runtimes": (16777232, 218686872),
    "services/api/private/runtimes/acquisition": (16777232, 218686873),
    "services/api/private/runtimes/acquisition/python-3.13.12-20260203": (16777232, 218686874),
    "docs": (16777232, 111871163),
    "docs/fund": (16777232, 211691098),
    "docs/fund/private": (16777232, 218681272),
}
REQUEST_REL = "docs/fund/PMO1-phase-A-runtime-construction-v7-owner-decision-request-2026-08-12.json"
REVIEW_REL = "docs/fund/PMO1-phase-A-runtime-construction-v7-owner-decision-request-independent-review-2026-08-12.json"
ACCEPTANCE_REL = "docs/fund/PMO1-phase-A-runtime-construction-v7-owner-acceptance-2026-08-12.json"
IMPLEMENTATION_REVIEW_REL = "docs/fund/PMO1-phase-A-runtime-construction-v7-implementation-independent-review-2026-08-12.json"
SCRIPT_REL = "services/api/scripts/construct_pmo1_phase_a_runtime_v7.py"
TEST_REL = "services/api/tests/test_construct_pmo1_phase_a_runtime_v7.py"

EXPECTED_ARGV = [
    HOST_RUNTIME,
    SCRIPT_REL,
    "--request", REQUEST_REL,
    "--request-review", REVIEW_REL,
    "--owner-acceptance", ACCEPTANCE_REL,
    "--implementation-review", IMPLEMENTATION_REVIEW_REL,
]

# Apple's bound /usr/bin/python3 developer-tool shim adds these deterministic
# variables after process launch. They are authenticated host metadata, not
# caller-controlled inputs; all other additions remain forbidden.
HOST_INJECTED_ENV = {
    "__CF_USER_TEXT_ENCODING": "0x1F5:0x0:0x0",
    "SDKROOT": "/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk",
    "CPATH": "/usr/local/include",
    "LIBRARY_PATH": "/usr/local/lib",
    "MANPATH": "/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk/usr/share/man:/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/usr/share/man:/Applications/Xcode.app/Contents/Developer/usr/share/man:/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/share/man:",
}

O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)


class ConstructionError(Exception):
    """A fail-closed construction error with a governed receipt code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def require(condition: bool, message: str, code: str = "EVIDENCE_CONFLICT") -> None:
    if not condition:
        raise ConstructionError(code, message)


def canonical_json(value: Any) -> bytes:
    try:
        text = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ConstructionError("EVIDENCE_CONFLICT", "value is not canonicalizable") from exc
    return text.encode("ascii") + b"\n"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_all(fd: int, limit: Optional[int] = None) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, 1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if limit is not None and total > limit:
            raise ConstructionError("EVIDENCE_CONFLICT", "file exceeds bounded size")
        chunks.append(chunk)
    return b"".join(chunks)


def copy_authenticated_descriptor(source_fd: int, destination_fd: int,
                                  expected_bytes: int, expected_sha256: str) -> bytes:
    """Copy from the retained source descriptor and authenticate both endpoints."""
    os.lseek(source_fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = os.read(source_fd, 1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        require(total <= expected_bytes, "source grew while snapshotting", "ARCHIVE_DESCRIPTOR_CHANGED")
        digest.update(chunk)
        view = memoryview(chunk)
        while view:
            written = os.write(destination_fd, view)
            require(written > 0, "short archive snapshot write", "CONSTRUCTION_IO")
            view = view[written:]
    require(total == expected_bytes and digest.hexdigest() == expected_sha256,
            "source identity changed while snapshotting", "ARCHIVE_DESCRIPTOR_CHANGED")
    os.fsync(destination_fd)
    snapshot = read_all(destination_fd, expected_bytes + 1)
    require(len(snapshot) == expected_bytes and sha256_bytes(snapshot) == expected_sha256,
            "archive snapshot identity differs", "ARCHIVE_DESCRIPTOR_CHANGED")
    return snapshot


def read_regular_at(parent_fd: int, name: str, max_bytes: int = 64 * 1024 * 1024) -> Tuple[bytes, os.stat_result]:
    require("/" not in name and name not in ("", ".", ".."), "invalid final basename")
    fd = os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=parent_fd)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode), "expected regular non-symlink file")
        require(before.st_size <= max_bytes, "file exceeds bounded size")
        raw = read_all(fd, max_bytes)
        after = os.fstat(fd)
        require((before.st_dev, before.st_ino, before.st_size) ==
                (after.st_dev, after.st_ino, after.st_size), "descriptor changed while reading")
        require(len(raw) == before.st_size, "short descriptor read")
        return raw, after
    finally:
        os.close(fd)


def parse_canonical_json(raw: bytes) -> Dict[str, Any]:
    try:
        value = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConstructionError("EVIDENCE_CONFLICT", "invalid JSON evidence") from exc
    require(type(value) is dict, "evidence must be a JSON object")
    require(raw == canonical_json(value), "evidence is not canonical JSON")
    return value


def parse_hash_bound_json(raw: bytes) -> Dict[str, Any]:
    """Parse an immutable governance input whose raw bytes are hash-bound."""
    try:
        value = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConstructionError("EVIDENCE_CONFLICT", "invalid hash-bound JSON") from exc
    require(type(value) is dict, "hash-bound evidence must be a JSON object")
    return value


def exact_keys(value: Mapping[str, Any], keys: Iterable[str], label: str) -> None:
    require(type(value) is dict and set(value) == set(keys), "%s keys differ" % label)


def lowercase_sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def positive_int(value: Any) -> bool:
    return type(value) is int and value > 0


def nonnegative_int(value: Any) -> bool:
    return type(value) is int and value >= 0


@dataclass(frozen=True)
class ArchivePolicy:
    compressed_bytes: int
    compressed_sha256: str
    uncompressed_bytes: int
    uncompressed_sha256: str
    member_count: int
    regular_count: int
    symlink_count: int
    prefix: str
    executable_member: str
    executable_bytes: int
    executable_sha256: str
    max_members: int = 4096
    max_file_bytes: int = 134217728
    max_total_bytes: int = 1073741824


REAL_ARCHIVE_POLICY = ArchivePolicy(
    compressed_bytes=17751064,
    compressed_sha256="740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37",
    uncompressed_bytes=49554432,
    uncompressed_sha256="6874f4d88140fd5a71e301842b7f083b18bcdb5d9100711c22ab3b2c25fddfb6",
    member_count=1891,
    regular_count=1883,
    symlink_count=8,
    prefix="python/",
    executable_member="python/bin/python3.13",
    executable_bytes=50264,
    executable_sha256="acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6",
)


@dataclass(frozen=True)
class ArchiveEntry:
    archive_path: str
    path: str
    kind: str
    mode: int
    data: bytes = b""
    target: str = ""

    def manifest(self) -> Dict[str, Any]:
        if self.kind == "regular_file":
            return {
                "bytes": len(self.data), "mode": "%04o" % self.mode,
                "path": self.path, "sha256": sha256_bytes(self.data),
                "type": self.kind,
            }
        return {"path": self.path, "target": self.target, "type": "symbolic_link"}


def _cstring(field: bytes, label: str, allow_empty: bool = False,
             allow_full_width: bool = False,
             ignore_tail_after_nul: bool = False) -> str:
    nul = field.find(b"\0")
    if nul < 0:
        require(allow_full_width, "%s lacks NUL terminator" % label, "ARCHIVE_POLICY")
        raw = field
    else:
        if not ignore_tail_after_nul:
            require(field[nul:] == b"\0" * (len(field) - nul),
                    "%s has nonzero padding" % label, "ARCHIVE_POLICY")
        raw = field[:nul]
    require(allow_empty or bool(raw), "%s is empty" % label, "ARCHIVE_POLICY")
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ConstructionError("ARCHIVE_POLICY", "%s is non-ASCII" % label) from exc


def _octal(field: bytes, label: str) -> int:
    require(field and not (field[0] & 0x80), "%s uses base-256" % label, "ARCHIVE_POLICY")
    terminator = None
    for i, byte in enumerate(field):
        if byte in (0, 32):
            terminator = i
            break
    require(terminator is not None, "%s lacks terminator" % label, "ARCHIVE_POLICY")
    require(all(byte in (0, 32) for byte in field[terminator:]), "%s padding invalid" % label, "ARCHIVE_POLICY")
    digits = field[:terminator].strip(b" ")
    require(bool(digits) and all(48 <= b <= 55 for b in digits), "%s is not octal" % label, "ARCHIVE_POLICY")
    return int(digits, 8)


def _normalized_path(path: str, prefix: str) -> str:
    require(path.startswith(prefix), "member is outside required prefix", "ARCHIVE_POLICY")
    stripped = path[len(prefix):]
    require(stripped and not stripped.startswith("/"), "empty or absolute member", "ARCHIVE_POLICY")
    parts = stripped.split("/")
    require(all(part not in ("", ".", "..") for part in parts), "member path is not normalized", "ARCHIVE_POLICY")
    require(all(all(ord(c) < 128 and c != "\0" for c in part) for part in parts), "member path is non-ASCII", "ARCHIVE_POLICY")
    return "/".join(parts)


def _confined_target(path: str, target: str) -> bool:
    if not target or target.startswith("/") or "\0" in target:
        return False
    if any(ord(c) >= 128 for c in target):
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
    require(len(raw) == policy.compressed_bytes, "compressed byte count differs", "ARCHIVE_POLICY")
    require(sha256_bytes(raw) == policy.compressed_sha256, "compressed SHA-256 differs", "ARCHIVE_POLICY")
    require(len(raw) >= 18, "gzip is truncated", "ARCHIVE_POLICY")
    require(raw[:10] == b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff", "gzip fixed header differs", "ARCHIVE_POLICY")
    payload, trailer = raw[10:-8], raw[-8:]
    decoder = zlib.decompressobj(-zlib.MAX_WBITS)
    try:
        result = decoder.decompress(payload, policy.uncompressed_bytes + 1)
        result += decoder.flush()
    except zlib.error as exc:
        raise ConstructionError("ARCHIVE_POLICY", "invalid DEFLATE stream") from exc
    require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
            "gzip must contain exactly one complete member", "ARCHIVE_POLICY")
    crc, size = struct.unpack("<II", trailer)
    require((zlib.crc32(result) & 0xFFFFFFFF) == crc, "gzip CRC differs", "ARCHIVE_POLICY")
    require((len(result) & 0xFFFFFFFF) == size, "gzip ISIZE differs", "ARCHIVE_POLICY")
    require(len(result) == policy.uncompressed_bytes, "uncompressed byte count differs", "ARCHIVE_POLICY")
    require(sha256_bytes(result) == policy.uncompressed_sha256, "uncompressed SHA-256 differs", "ARCHIVE_POLICY")
    return result


def parse_ustar(stream: bytes, policy: ArchivePolicy) -> List[ArchiveEntry]:
    entries: List[ArchiveEntry] = []
    offset = 0
    regular_count = symlink_count = total_bytes = 0
    seen: set = set()
    while True:
        require(offset + 512 <= len(stream), "tar missing end blocks", "ARCHIVE_POLICY")
        header = stream[offset:offset + 512]
        if header == b"\0" * 512:
            require(offset + 1024 <= len(stream) and stream[offset + 512:offset + 1024] == b"\0" * 512,
                    "tar requires two zero end blocks", "ARCHIVE_POLICY")
            require(stream[offset + 1024:] == b"\0" * (len(stream) - offset - 1024),
                    "tar has trailing nonzero data", "ARCHIVE_POLICY")
            break
        require(len(entries) < policy.max_members, "too many archive members", "ARCHIVE_POLICY")
        require(header[257:263] == b"ustar\0" and header[263:265] == b"00", "not raw ustar", "ARCHIVE_POLICY")
        kind_byte = header[156:157]
        require(kind_byte in (b"0", b"2"), "unsupported archive member type", "ARCHIVE_POLICY")
        name = _cstring(header[0:100], "name", allow_full_width=True,
                        ignore_tail_after_nul=True)
        prefix = _cstring(header[345:500], "prefix", allow_empty=True, allow_full_width=True)
        archive_path = prefix + "/" + name if prefix else name
        path = _normalized_path(archive_path, policy.prefix)
        require(path not in seen, "duplicate archive member", "ARCHIVE_POLICY")
        seen.add(path)
        mode = _octal(header[100:108], "mode")
        size = _octal(header[124:136], "size")
        checksum = _octal(header[148:156], "checksum")
        check_header = bytearray(header)
        check_header[148:156] = b"        "
        require(sum(check_header) == checksum, "tar checksum differs", "ARCHIVE_POLICY")
        offset += 512
        if kind_byte == b"0":
            require(header[157:257] == b"\0" * 100,
                    "regular-file linkname must be empty and zero padded", "ARCHIVE_POLICY")
            require(size <= policy.max_file_bytes, "member exceeds size limit", "ARCHIVE_POLICY")
            require(offset + size <= len(stream), "regular payload truncated", "ARCHIVE_POLICY")
            data = stream[offset:offset + size]
            padded = (size + 511) // 512 * 512
            require(offset + padded <= len(stream), "regular padding truncated", "ARCHIVE_POLICY")
            require(stream[offset + size:offset + padded] == b"\0" * (padded - size),
                    "regular padding is nonzero", "ARCHIVE_POLICY")
            total_bytes += size
            require(total_bytes <= policy.max_total_bytes, "archive payload exceeds total limit", "ARCHIVE_POLICY")
            normalized_mode = 0o755 if mode & 0o111 else 0o644
            entries.append(ArchiveEntry(archive_path, path, "regular_file", normalized_mode, data=data))
            regular_count += 1
            offset += padded
        else:
            require(size == 0, "symlink payload must be empty", "ARCHIVE_POLICY")
            target = _cstring(header[157:257], "linkname")
            require(_confined_target(path, target), "symlink target escapes or is not normalized", "ARCHIVE_POLICY")
            entries.append(ArchiveEntry(archive_path, path, "symbolic_link", 0, target=target))
            symlink_count += 1

    require(len(entries) == policy.member_count, "archive member count differs", "ARCHIVE_POLICY")
    require(regular_count == policy.regular_count and symlink_count == policy.symlink_count,
            "archive type counts differ", "ARCHIVE_POLICY")
    paths = {entry.path: entry.kind for entry in entries}
    for path in paths:
        parts = path.split("/")
        for i in range(1, len(parts)):
            ancestor = "/".join(parts[:i])
            require(ancestor not in paths, "payload member is an ancestor of another", "ARCHIVE_POLICY")
    executable = [entry for entry in entries if entry.archive_path == policy.executable_member]
    require(len(executable) == 1 and executable[0].kind == "regular_file", "bound executable absent", "ARCHIVE_POLICY")
    require(len(executable[0].data) == policy.executable_bytes and
            sha256_bytes(executable[0].data) == policy.executable_sha256,
            "bound executable identity differs", "ARCHIVE_POLICY")
    return entries


def validate_archive(raw: bytes, policy: ArchivePolicy) -> List[ArchiveEntry]:
    return parse_ustar(decode_single_gzip(raw, policy), policy)


def implied_directories(entries: Sequence[ArchiveEntry]) -> List[str]:
    result = set()
    for entry in entries:
        parts = entry.path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            result.add("/".join(parts[:i]))
    return sorted(result, key=lambda p: (p.count("/"), p.encode("ascii")))


def build_manifest(entries: Sequence[ArchiveEntry], archive_sha256: str,
                   destination_root: str) -> Dict[str, Any]:
    values: List[Dict[str, Any]] = [
        {"mode": "0755", "path": path, "type": "directory"}
        for path in implied_directories(entries)
    ]
    values.extend(entry.manifest() for entry in entries)
    values.sort(key=lambda item: item["path"].encode("ascii"))
    require(all(values[i - 1]["path"] < values[i]["path"] for i in range(1, len(values))),
            "manifest paths are not unique")
    return {
        "archive_sha256": archive_sha256,
        "artifact": "PMO1_phase_A_runtime_construction_v7_tree_manifest",
        "destination_root": destination_root,
        "entries": values,
        "run_id": RUN_ID,
        "schema_version": "1.0",
    }


def _open_dir_at(parent_fd: int, name: str) -> int:
    return os.open(name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY, dir_fd=parent_fd)


def _walk_dir(root_fd: int, components: Sequence[str]) -> int:
    current = os.dup(root_fd)
    try:
        for component in components:
            child = _open_dir_at(current, component)
            os.close(current)
            current = child
        return current
    except Exception:
        os.close(current)
        raise


class BoundWorkspace:
    """Retained, authenticated parent descriptors for every governed operation."""

    def __init__(self, descriptors: Mapping[str, int]):
        self._descriptors = dict(descriptors)

    @classmethod
    def authenticate(cls, root_fd: int) -> "BoundWorkspace":
        retained: Dict[str, int] = {"": os.dup(root_fd)}
        try:
            root_stat = os.fstat(retained[""])
            require((root_stat.st_dev, root_stat.st_ino) == EXPECTED_ANCESTRY[""],
                    "workspace root identity differs")
            for path in sorted((p for p in EXPECTED_ANCESTRY if p), key=lambda p: (p.count("/"), p)):
                parent_path, _, leaf = path.rpartition("/")
                fd = _open_dir_at(retained[parent_path], leaf)
                observed = os.fstat(fd)
                require((observed.st_dev, observed.st_ino) == EXPECTED_ANCESTRY[path],
                        "directory identity differs: %s" % path)
                retained[path] = fd
            return cls(retained)
        except Exception:
            for descriptor in retained.values():
                os.close(descriptor)
            raise

    @classmethod
    def synthetic(cls, root: Path) -> "BoundWorkspace":
        """Create a descriptor context for a synthetic workspace only."""
        descriptors: Dict[str, int] = {}
        for relative in EXPECTED_ANCESTRY:
            path = root / relative
            path.mkdir(parents=True, exist_ok=True)
            descriptors[relative] = os.open(str(path), os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY)
        return cls(descriptors)

    def parent(self, relative: str) -> Tuple[int, str]:
        require(relative and not relative.startswith("/"), "path must be repository-relative")
        parent_path, separator, name = relative.rpartition("/")
        require(bool(separator) and name not in ("", ".", "..") and "/" not in name,
                "path lacks an exact final basename")
        require(parent_path in self._descriptors, "parent descriptor is not authenticated: %s" % parent_path)
        return self._descriptors[parent_path], name

    def directory(self, relative: str) -> int:
        require(relative in self._descriptors, "directory descriptor is not authenticated: %s" % relative)
        return self._descriptors[relative]

    def bind_absent_child_directory(self, parent_path: str, name: str, mode: int) -> int:
        require(parent_path in self._descriptors and "/" not in name and name not in ("", ".", ".."),
                "invalid dynamic directory binding")
        path = parent_path + "/" + name if parent_path else name
        require(path not in self._descriptors, "dynamic directory already bound")
        os.mkdir(name, mode, dir_fd=self._descriptors[parent_path])
        descriptor = _open_dir_at(self._descriptors[parent_path], name)
        self._descriptors[path] = descriptor
        return descriptor

    def bind_existing_child_directory(self, parent_path: str, name: str) -> int:
        path = parent_path + "/" + name if parent_path else name
        if path not in self._descriptors:
            self._descriptors[path] = _open_dir_at(self._descriptors[parent_path], name)
        return self._descriptors[path]

    def close(self) -> None:
        for descriptor in self._descriptors.values():
            os.close(descriptor)
        self._descriptors.clear()


def extract_entries(root_fd: int, entries: Sequence[ArchiveEntry]) -> None:
    for path in implied_directories(entries):
        parts = path.split("/")
        parent = _walk_dir(root_fd, parts[:-1])
        try:
            os.mkdir(parts[-1], 0o755, dir_fd=parent)
            child = _open_dir_at(parent, parts[-1])
            try:
                os.fchmod(child, 0o755)
            finally:
                os.close(child)
        finally:
            os.close(parent)
    for entry in sorted((e for e in entries if e.kind == "regular_file"), key=lambda e: e.path):
        parts = entry.path.split("/")
        parent = _walk_dir(root_fd, parts[:-1])
        fd = -1
        try:
            fd = os.open(parts[-1], os.O_RDWR | os.O_CREAT | os.O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                         0o600, dir_fd=parent)
            view = memoryview(entry.data)
            while view:
                written = os.write(fd, view)
                require(written > 0, "short extraction write", "CONSTRUCTION_IO")
                view = view[written:]
            os.fchmod(fd, entry.mode)
            os.fsync(fd)
            require(read_all(fd) == entry.data, "extracted file verification failed", "CONSTRUCTION_IO")
        finally:
            if fd >= 0:
                os.close(fd)
            os.close(parent)
    for entry in sorted((e for e in entries if e.kind == "symbolic_link"), key=lambda e: e.path):
        parts = entry.path.split("/")
        parent = _walk_dir(root_fd, parts[:-1])
        try:
            os.symlink(entry.target, parts[-1], dir_fd=parent)
        finally:
            os.close(parent)
    for path in reversed(implied_directories(entries)):
        directory = _walk_dir(root_fd, path.split("/"))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def enumerate_tree(root_fd: int) -> List[Dict[str, Any]]:
    """Enumerate only a newly built tree, never following symlinks."""
    result: List[Dict[str, Any]] = []

    def visit(directory_fd: int, prefix: str) -> None:
        names = os.listdir(directory_fd)
        for name in sorted(names, key=lambda s: s.encode("ascii")):
            require(name not in (".", "..") and "/" not in name, "invalid directory entry", "DESTINATION_AUTHENTICATION")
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
                raw, final = read_regular_at(directory_fd, name, 134217728)
                result.append({"bytes": len(raw), "mode": "%04o" % stat.S_IMODE(final.st_mode),
                               "path": path, "sha256": sha256_bytes(raw), "type": "regular_file"})
            elif stat.S_ISLNK(observed.st_mode):
                result.append({"path": path, "target": os.readlink(name, dir_fd=directory_fd), "type": "symbolic_link"})
            else:
                raise ConstructionError("DESTINATION_AUTHENTICATION", "unexpected destination entry type")

    visit(root_fd, "")
    result.sort(key=lambda item: item["path"].encode("ascii"))
    return result


def atomic_publish_json(parent_fd: int, pending: str, final: str, value: Mapping[str, Any]) -> str:
    raw = canonical_json(value)
    fd = os.open(pending, os.O_RDWR | os.O_CREAT | os.O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                 0o600, dir_fd=parent_fd)
    try:
        before = os.fstat(fd)
        view = memoryview(raw)
        while view:
            written = os.write(fd, view)
            require(written > 0, "short evidence write", "TERMINAL_PUBLICATION")
            view = view[written:]
        os.fsync(fd)
        observed = read_all(fd, len(raw))
        after = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and stat.S_ISREG(after.st_mode),
                "pending evidence is not regular", "TERMINAL_PUBLICATION")
        require((before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
                and after.st_size == len(raw) and len(observed) == len(raw)
                and sha256_bytes(observed) == sha256_bytes(raw) and observed == raw,
                "pending evidence verification failed", "TERMINAL_PUBLICATION")
        os.link(pending, final, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
        os.fsync(parent_fd)
        os.unlink(pending, dir_fd=parent_fd)
        os.fsync(parent_fd)
        return sha256_bytes(raw)
    finally:
        os.close(fd)


def recover_matching_pending(parent_fd: int, pending: str, final: str,
                             expected: Optional[bytes] = None) -> Optional[str]:
    try:
        pending_raw, pending_stat = read_regular_at(parent_fd, pending)
    except FileNotFoundError:
        return None
    if expected is not None:
        require(pending_raw == expected, "pending evidence differs")
    try:
        final_raw, final_stat = read_regular_at(parent_fd, final)
    except FileNotFoundError:
        if expected is None:
            digest = sha256_bytes(pending_raw)
            os.unlink(pending, dir_fd=parent_fd)
            os.fsync(parent_fd)
            return digest
        os.unlink(pending, dir_fd=parent_fd)
        os.fsync(parent_fd)
        return sha256_bytes(pending_raw)
    require((pending_stat.st_dev, pending_stat.st_ino) == (final_stat.st_dev, final_stat.st_ino) and
            pending_raw == final_raw, "pending is not the final hard link")
    os.unlink(pending, dir_fd=parent_fd)
    os.fsync(parent_fd)
    return sha256_bytes(pending_raw)


def rename_exclusive(parent_fd: int, source: str, destination: str) -> None:
    require(sys.platform == "darwin", "exclusive destination commit requires Darwin", "DESTINATION_COMMIT")
    libc = ctypes.CDLL(None, use_errno=True)
    function = getattr(libc, "renameatx_np", None)
    require(function is not None, "renameatx_np unavailable", "DESTINATION_COMMIT")
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    function.restype = ctypes.c_int
    if function(parent_fd, source.encode("ascii"), parent_fd, destination.encode("ascii"), 0x00000004) != 0:
        error = ctypes.get_errno()
        raise ConstructionError("DESTINATION_COMMIT", "exclusive rename failed: %s" % os.strerror(error))
    os.fsync(parent_fd)


def _validate_request_review(value: Dict[str, Any], request_hash: str) -> None:
    exact_keys(value, ["artifact", "authority_assessment", "findings", "reviewed_request", "reviewer",
                       "schema_version", "severity_counts", "verdict"], "request review")
    require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_owner_decision_request_independent_review",
            "request-review artifact differs")
    require(value["schema_version"] == "1.0" and value["verdict"] == "pass_for_owner_acceptance",
            "request-review verdict differs")
    require(value["findings"] == [] and value["severity_counts"] == {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "request review is not clean")
    require(value["reviewed_request"] == {"path": REQUEST_REL, "sha256": request_hash},
            "reviewed request binding differs")
    require(value["reviewer"] == {"identity": "independent_codex_reviewer", "independent_from_implementation": True, "no_files_modified": True},
            "request-review independence differs")
    require(value["authority_assessment"] == {"least_authority": True, "prohibited_actions_preserved": True},
            "request-review authority assessment differs")


def _validate_acceptance(value: Dict[str, Any], request: Dict[str, Any], request_hash: str,
                         review_hash: str) -> None:
    exact_keys(value, ["accepted_authority", "accepted_request_sha256", "accepted_review_sha256", "artifact",
                       "owner_profile_id", "schema_version", "status"], "owner acceptance")
    require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_owner_acceptance",
            "owner-acceptance artifact differs")
    require(value["schema_version"] == "1.0" and value["owner_profile_id"] == "pilot_project_owner_personal_fund",
            "owner-acceptance identity differs")
    require(value["accepted_request_sha256"] == request_hash and value["accepted_review_sha256"] == review_hash,
            "owner-acceptance governing hashes differ")
    require(value["accepted_authority"] == request["authority_requested"], "accepted authority differs")
    require(value["status"] == "accepted_for_implementation_testing_review_and_one_conditional_authority_consuming_attempt_only",
            "owner-acceptance status differs")


def _validate_implementation_review(value: Dict[str, Any], hashes: Mapping[str, str],
                                    file_hashes: Mapping[str, str]) -> None:
    exact_keys(value, ["artifact", "authority_assessment", "findings", "governing_hashes", "reviewed_files",
                       "reviewer", "schema_version", "severity_counts", "test_evidence", "verdict"], "implementation review")
    require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_implementation_independent_review",
            "implementation-review artifact differs")
    require(value["schema_version"] == "1.0" and value["verdict"] == "pass_for_one_authority_consuming_construction_attempt",
            "implementation-review verdict differs")
    require(value["findings"] == [] and value["severity_counts"] == {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
            "implementation review is not clean")
    require(value["governing_hashes"] == dict(hashes) and value["reviewed_files"] == dict(file_hashes),
            "implementation-review hash bindings differ")
    require(value["reviewer"] == {"identity": "independent_codex_reviewer", "independent_from_implementation": True, "no_files_modified": True},
            "implementation-review independence differs")
    require(value["authority_assessment"] == {"constructed_runtime_not_executed": True, "network_absent": True,
                                               "private_data_absent": True, "prohibited_actions_preserved": True},
            "implementation-review authority assessment differs")
    evidence = value["test_evidence"]
    exact_keys(evidence, ["passed", "private_data_access", "synthetic_only", "test_file", "tests_run"], "test evidence")
    require(evidence["passed"] is True and evidence["private_data_access"] is False and evidence["synthetic_only"] is True,
            "implementation-review test claims differ")
    require(evidence["test_file"] == TEST_REL and positive_int(evidence["tests_run"]),
            "implementation-review test evidence differs")


def authority_marker(request_hash: str, review_hash: str, acceptance_hash: str,
                     implementation_review_hash: str, file_hashes: Mapping[str, str]) -> Dict[str, Any]:
    return {
        "artifact": "PMO1_phase_A_runtime_construction_v7_authority_marker",
        "authority": "one_archive_only_filesystem_construction_no_constructed_runtime_execution_private_data_or_investment_action",
        "implementation_file_hashes": dict(file_hashes),
        "implementation_review_sha256": implementation_review_hash,
        "nonce": NONCE,
        "owner_acceptance_sha256": acceptance_hash,
        "request_review_sha256": review_hash,
        "request_sha256": request_hash,
        "run_id": RUN_ID,
        "schema_version": "1.0",
        "status": "CONSUMED",
    }


def validate_invocation(argv: Sequence[str]) -> None:
    require(os.getcwd() == WORKSPACE, "working directory differs")
    # ``main`` receives only the option tail; the governed command also binds
    # the interpreter and script in its first two positions.
    require(list(argv) == EXPECTED_ARGV[2:], "argv differs from accepted invocation")
    actual_env = dict(os.environ)
    for key, expected in HOST_INJECTED_ENV.items():
        if key in actual_env:
            require(actual_env.pop(key) == expected, "host-injected environment differs")
    require(actual_env == EXPECTED_ENV, "environment differs or contains unapproved keys")
    runtime_fd = os.open(HOST_RUNTIME, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW)
    try:
        raw = read_all(runtime_fd, HOST_RUNTIME_BYTES + 1)
        require(len(raw) == HOST_RUNTIME_BYTES and sha256_bytes(raw) == HOST_RUNTIME_SHA256,
                "host runtime identity differs")
    finally:
        os.close(runtime_fd)


def _optional_regular(workspace: BoundWorkspace, relative: str) -> Optional[Tuple[bytes, os.stat_result]]:
    parent, name = workspace.parent(relative)
    try:
        return read_regular_at(parent, name)
    except FileNotFoundError:
        return None


def _path_exists(workspace: BoundWorkspace, relative: str) -> bool:
    parent, name = workspace.parent(relative)
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _recover_governed_pending(workspace: BoundWorkspace, pending_rel: str, final_rel: str,
                              expected: Optional[bytes] = None) -> Optional[str]:
    pending_parent, pending_name = workspace.parent(pending_rel)
    final_parent, final_name = workspace.parent(final_rel)
    require((os.fstat(pending_parent).st_dev, os.fstat(pending_parent).st_ino) ==
            (os.fstat(final_parent).st_dev, os.fstat(final_parent).st_ino),
            "cross-directory pending recovery is forbidden")
    return recover_matching_pending(pending_parent, pending_name, final_name, expected)


FAILURE_CODES = {
    "ARCHIVE_DESCRIPTOR_CHANGED", "ARCHIVE_POLICY", "CONSTRUCTION_IO",
    "DESTINATION_AUTHENTICATION", "DESTINATION_COMMIT", "EVIDENCE_CONFLICT",
    "INTERRUPTED_AFTER_CONSUMPTION", "MANIFEST_PUBLICATION", "TERMINAL_PUBLICATION",
}
SNAPSHOT_RESULTS = {"ABSENT", "PRESENT_REGULAR", "PRESENT_DIRECTORY", "PRESENT_SYMLINK",
                    "PRESENT_OTHER", "LOOKUP_ERROR"}
SNAPSHOT_ERRORS = {"EACCES", "EIO", "ELOOP", "ENAMETOOLONG", "ENOTDIR", "ESTALE", "UNKNOWN"}


def _validate_manifest(value: Dict[str, Any], request: Mapping[str, Any]) -> None:
    exact_keys(value, ["archive_sha256", "artifact", "destination_root", "entries", "run_id", "schema_version"],
               "tree manifest")
    require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_tree_manifest" and
            value["schema_version"] == "1.0" and value["run_id"] == RUN_ID,
            "tree-manifest identity differs")
    require(value["archive_sha256"] == request["bindings"]["archive"]["sha256"] and
            value["destination_root"] == request["governed_paths"]["destination_root"],
            "tree-manifest governing values differ")
    entries = value["entries"]
    require(type(entries) is list and bool(entries), "tree-manifest entries must be nonempty")
    prior = None
    for entry in entries:
        require(type(entry) is dict and type(entry.get("path")) is str and entry["path"],
                "tree-manifest entry path differs")
        path = entry["path"]
        require(path.isascii() and not path.startswith("/") and all(p not in ("", ".", "..") for p in path.split("/")),
                "tree-manifest path is not normalized")
        require(prior is None or prior.encode("ascii") < path.encode("ascii"), "tree-manifest order differs")
        prior = path
        kind = entry.get("type")
        if kind == "directory":
            exact_keys(entry, ["mode", "path", "type"], "directory manifest entry")
            require(entry["mode"] == "0755", "directory mode differs")
        elif kind == "regular_file":
            exact_keys(entry, ["bytes", "mode", "path", "sha256", "type"], "file manifest entry")
            require(nonnegative_int(entry["bytes"]) and entry["mode"] in ("0644", "0755") and
                    lowercase_sha(entry["sha256"]), "file manifest values differ")
        elif kind == "symbolic_link":
            exact_keys(entry, ["path", "target", "type"], "symlink manifest entry")
            require(type(entry["target"]) is str and _confined_target(path, entry["target"]),
                    "symlink manifest target differs")
        else:
            raise ConstructionError("EVIDENCE_CONFLICT", "unknown tree-manifest entry type")


def _validate_failure_snapshot(value: Any, request: Mapping[str, Any]) -> None:
    order = ["destination_parent", "destination_root", "temporary_root", "archive_snapshot",
             "manifest_final", "success_receipt_final", "failure_receipt_final"]
    require(type(value) is list and len(value) == len(order), "failure snapshot length differs")
    for index, (entry, key) in enumerate(zip(value, order), 1):
        exact_keys(entry, ["error_code", "path", "result", "sequence"], "failure snapshot entry")
        require(entry["sequence"] == index and entry["path"] == request["governed_paths"][key],
                "failure snapshot position differs")
        require(entry["result"] in SNAPSHOT_RESULTS, "failure snapshot result differs")
        if entry["result"] == "LOOKUP_ERROR":
            require(entry["error_code"] in SNAPSHOT_ERRORS, "failure snapshot error differs")
        else:
            require(entry["error_code"] is None, "failure snapshot unexpected error")


def _validate_terminal_receipt(value: Dict[str, Any], marker_sha: str, success: bool,
                               request: Mapping[str, Any], manifest_raw: Optional[bytes]) -> None:
    if success:
        exact_keys(value, ["archive", "artifact", "authority", "destination", "execution_claims",
                           "marker_sha256", "run_id", "schema_version", "status", "tree_manifest"], "success receipt")
        require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_filesystem_receipt" and
                value["status"] == "FILESYSTEM_CONSTRUCTION_COMPLETE", "success receipt identity differs")
        require(value["execution_claims"] == {"compatibility_observed": False,
                                               "constructed_runtime_executed": False,
                                               "interpreter_version_observed": False},
                "success receipt execution claims differ")
        require(value["authority"] == "filesystem_identity_only_no_constructed_runtime_execution_private_data_or_investment_action",
                "success receipt authority differs")
        require(value["archive"] == request["bindings"]["archive"], "success receipt archive differs")
        expected_destination = {
            "executable_bytes": request["bindings"]["archive_executable"]["bytes"],
            "executable_mode": request["bindings"]["archive_executable"]["mode"],
            "executable_path": request["bindings"]["archive_executable"]["destination_path"],
            "executable_sha256": request["bindings"]["archive_executable"]["sha256"],
            "root": request["governed_paths"]["destination_root"], "root_mode": "0755",
        }
        require(value["destination"] == expected_destination, "success receipt destination differs")
        exact_keys(value["tree_manifest"], ["bytes", "entries", "path", "sha256"], "receipt manifest binding")
        require(manifest_raw is not None, "success receipt requires manifest final")
        manifest = parse_canonical_json(manifest_raw)
        _validate_manifest(manifest, request)
        require(value["tree_manifest"] == {
            "bytes": len(manifest_raw), "entries": len(manifest["entries"]),
            "path": request["governed_paths"]["manifest_final"], "sha256": sha256_bytes(manifest_raw),
        }, "success receipt manifest binding differs")
    else:
        exact_keys(value, ["artifact", "authority", "error_code", "marker_sha256", "ordered_path_snapshot",
                           "orphan_pending_hashes", "run_id", "schema_version", "status"], "failure receipt")
        require(value["artifact"] == "PMO1_phase_A_runtime_construction_v7_failure_receipt" and
                value["status"] == "FAILED", "failure receipt identity differs")
        require(value["authority"] == "zero_action_terminal_evidence_only" and
                value["error_code"] in FAILURE_CODES, "failure receipt authority or code differs")
        _validate_failure_snapshot(value["ordered_path_snapshot"], request)
        exact_keys(value["orphan_pending_hashes"], ["authority_marker_pending", "failure_receipt_pending",
                                                    "manifest_pending", "success_receipt_pending"],
                   "orphan pending hashes")
        require(all(item is None or lowercase_sha(item) for item in value["orphan_pending_hashes"].values()),
                "orphan pending hash differs")
    require(value["schema_version"] == "1.0" and value["run_id"] == RUN_ID and
            value["marker_sha256"] == marker_sha, "terminal receipt governing binding differs")


def _cleanup_terminal_pending(workspace: BoundWorkspace, governed: Mapping[str, str]) -> None:
    """After terminal validation, remove only pending hard links to exact finals."""
    for pending_key, final_key in _pending_pairs():
        if not _path_exists(workspace, governed[pending_key]):
            continue
        require(_path_exists(workspace, governed[final_key]), "terminal pending lacks final")
        _recover_governed_pending(workspace, governed[pending_key], governed[final_key])


def preflight_or_handle_reentry(workspace: BoundWorkspace, request: Mapping[str, Any],
                                marker: Mapping[str, Any]) -> bool:
    """Return True for a fresh attempt; handle terminal/reentry and return False."""
    governed = request["governed_paths"]
    marker_raw = canonical_json(marker)
    marker_final = _optional_regular(workspace, governed["authority_marker_final"])
    if marker_final is None:
        _recover_governed_pending(workspace, governed["authority_marker_pending"],
                                  governed["authority_marker_final"], marker_raw)
        # The destination parent is itself required absent; its children are then
        # absent by construction and cannot be pathname-traversed before binding.
        for key in ("authority_marker_final", "manifest_final", "manifest_pending",
                    "success_receipt_final", "success_receipt_pending", "failure_receipt_final",
                    "failure_receipt_pending", "destination_parent"):
            require(not _path_exists(workspace, governed[key]), "fresh-start governed path exists: %s" % key)
        return True

    require(marker_final[0] == marker_raw, "authority marker is malformed or unbound")
    marker_sha = sha256_bytes(marker_raw)
    success = _optional_regular(workspace, governed["success_receipt_final"])
    failure = _optional_regular(workspace, governed["failure_receipt_final"])
    require(not (success and failure), "both terminal receipts exist")
    if success or failure:
        terminal = success if success else failure
        assert terminal is not None
        manifest = _optional_regular(workspace, governed["manifest_final"])
        _validate_terminal_receipt(parse_canonical_json(terminal[0]), marker_sha, success is not None,
                                   request, manifest[0] if manifest else None)
        _cleanup_terminal_pending(workspace, governed)
        return False

    orphan_hashes = {"authority_marker_pending": None, "failure_receipt_pending": None,
                     "manifest_pending": None, "success_receipt_pending": None}
    for pending_key, final_key in [
        ("authority_marker_pending", "authority_marker_final"),
        ("manifest_pending", "manifest_final"),
        ("success_receipt_pending", "success_receipt_final"),
        ("failure_receipt_pending", "failure_receipt_final"),
    ]:
        if _path_exists(workspace, governed[pending_key]):
            expected = marker_raw if pending_key == "authority_marker_pending" else None
            orphan_hashes[pending_key] = _recover_governed_pending(workspace, governed[pending_key],
                                                                  governed[final_key], expected)
    receipt = _failure_receipt(workspace, request, marker_sha, "INTERRUPTED_AFTER_CONSUMPTION")
    receipt["orphan_pending_hashes"] = orphan_hashes
    docs_fd = workspace.directory("docs/fund")
    atomic_publish_json(docs_fd, os.path.basename(governed["failure_receipt_pending"]),
                        os.path.basename(governed["failure_receipt_final"]), receipt)
    return False


def load_gate(workspace: BoundWorkspace, relative: str,
              expected_hash: Optional[str] = None) -> Tuple[Dict[str, Any], str]:
    parent, name = workspace.parent(relative)
    raw, _ = read_regular_at(parent, name)
    digest = sha256_bytes(raw)
    if expected_hash is not None:
        require(digest == expected_hash, "%s hash differs" % relative)
    return parse_hash_bound_json(raw), digest


def authenticate_bound_regular(workspace: BoundWorkspace, binding: Mapping[str, Any]) -> None:
    parent, name = workspace.parent(binding["path"])
    raw, observed = read_regular_at(parent, name)
    require(stat.S_ISREG(observed.st_mode) and len(raw) == binding.get("bytes", len(raw)) and
            sha256_bytes(raw) == binding["sha256"], "bound regular-file identity differs: %s" % binding["path"])


def authenticate_gates(workspace: BoundWorkspace) -> Tuple[Dict[str, Any], Dict[str, str], Dict[str, str], str]:
    request, request_hash = load_gate(workspace, REQUEST_REL, REQUEST_SHA256)
    review, review_hash = load_gate(workspace, REVIEW_REL, REQUEST_REVIEW_SHA256)
    _validate_request_review(review, request_hash)
    acceptance, acceptance_hash = load_gate(workspace, ACCEPTANCE_REL)
    _validate_acceptance(acceptance, request, request_hash, review_hash)
    file_hashes: Dict[str, str] = {}
    for relative in (SCRIPT_REL, TEST_REL):
        parent, name = workspace.parent(relative)
        raw, _ = read_regular_at(parent, name)
        file_hashes[relative] = sha256_bytes(raw)
    implementation_review, implementation_review_hash = load_gate(workspace, IMPLEMENTATION_REVIEW_REL)
    governing = {"request": request_hash, "request_review": review_hash, "owner_acceptance": acceptance_hash}
    _validate_implementation_review(implementation_review, governing, file_hashes)
    authenticate_bound_regular(workspace, request["bindings"]["runner"])
    authenticate_bound_regular(workspace, request["bindings"]["runner_implementation_review"])
    return request, governing, file_hashes, implementation_review_hash


def main(argv: Optional[Sequence[str]] = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    validate_invocation(args_list)
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--request-review", required=True)
    parser.add_argument("--owner-acceptance", required=True)
    parser.add_argument("--implementation-review", required=True)
    parser.parse_args(args_list)
    root_fd = os.open(WORKSPACE, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY)
    try:
        workspace = BoundWorkspace.authenticate(root_fd)
        request, governing, file_hashes, implementation_review_hash = authenticate_gates(workspace)
        marker = authority_marker(
            governing["request"], governing["request_review"], governing["owner_acceptance"],
            implementation_review_hash, file_hashes,
        )
        # Production construction is intentionally reached only after every gate is
        # authenticated.  The filesystem engine is kept separate and synthetic-testable.
        if not preflight_or_handle_reentry(workspace, request, marker):
            return 0
        return _run_production(workspace, request, marker)
    finally:
        if "workspace" in locals():
            workspace.close()
        os.close(root_fd)


def _pending_pairs() -> List[Tuple[str, str]]:
    return [
        ("authority_marker_pending", "authority_marker_final"),
        ("manifest_pending", "manifest_final"),
        ("success_receipt_pending", "success_receipt_final"),
        ("failure_receipt_pending", "failure_receipt_final"),
    ]


def _normal_failure(workspace: BoundWorkspace, request: Mapping[str, Any], marker_raw: bytes,
                    marker_sha: str, code: str) -> None:
    """Classify terminal state, recover only governed pending files, publish once."""
    governed = request["governed_paths"]
    success = _optional_regular(workspace, governed["success_receipt_final"])
    failure = _optional_regular(workspace, governed["failure_receipt_final"])
    require(not (success and failure), "both terminal receipts exist after failure")
    if success is not None:
        manifest = _optional_regular(workspace, governed["manifest_final"])
        _validate_terminal_receipt(parse_canonical_json(success[0]), marker_sha, True, request,
                                   manifest[0] if manifest else None)
        _cleanup_terminal_pending(workspace, governed)
        return
    if failure is not None:
        _validate_terminal_receipt(parse_canonical_json(failure[0]), marker_sha, False, request, None)
        _cleanup_terminal_pending(workspace, governed)
        return
    orphan_hashes = {"authority_marker_pending": None, "failure_receipt_pending": None,
                     "manifest_pending": None, "success_receipt_pending": None}
    for pending_key, final_key in _pending_pairs():
        if not _path_exists(workspace, governed[pending_key]):
            continue
        expected = marker_raw if pending_key == "authority_marker_pending" else None
        orphan_hashes[pending_key] = _recover_governed_pending(
            workspace, governed[pending_key], governed[final_key], expected)
    # Reclassify after recovery. A success final is an absolute prohibition on
    # failure publication, including a success final exposed by a hard link.
    require(_optional_regular(workspace, governed["success_receipt_final"]) is None,
            "success final visible; failure publication prohibited")
    require(_optional_regular(workspace, governed["failure_receipt_final"]) is None,
            "failure final became visible during recovery")
    receipt = _failure_receipt(workspace, request, marker_sha, code)
    receipt["orphan_pending_hashes"] = orphan_hashes
    docs_fd = workspace.directory("docs/fund")
    atomic_publish_json(docs_fd, os.path.basename(governed["failure_receipt_pending"]),
                        os.path.basename(governed["failure_receipt_final"]), receipt)


def _run_production(workspace: BoundWorkspace, request: Dict[str, Any], marker: Dict[str, Any]) -> int:
    """Execute the accepted one-attempt state machine.

    No archive member is ever executed. Synthetic tests call this engine only with
    temporary archives and a synthetic descriptor context.
    """
    governed = request["governed_paths"]
    docs_fd = workspace.directory("docs/fund")
    api_fd = workspace.directory("services/api")
    archive_parent, archive_name = workspace.parent(request["bindings"]["archive"]["path"])
    marker_raw = canonical_json(marker)
    try:
        archive_fd = os.open(archive_name, os.O_RDONLY | O_CLOEXEC | O_NOFOLLOW, dir_fd=archive_parent)
        try:
            before = os.fstat(archive_fd)
            require(stat.S_ISREG(before.st_mode), "archive is not regular", "ARCHIVE_POLICY")
            archive_raw = read_all(archive_fd, REAL_ARCHIVE_POLICY.compressed_bytes + 1)
            after = os.fstat(archive_fd)
            require((before.st_dev, before.st_ino, before.st_size) == (after.st_dev, after.st_ino, after.st_size),
                    "archive descriptor changed", "ARCHIVE_DESCRIPTOR_CHANGED")
            validate_archive(archive_raw, REAL_ARCHIVE_POLICY)
            marker_sha = sha256_bytes(marker_raw)
            try:
                published_marker_sha = atomic_publish_json(
                    docs_fd, os.path.basename(governed["authority_marker_pending"]),
                    os.path.basename(governed["authority_marker_final"]), marker,
                )
                require(published_marker_sha == marker_sha,
                        "published marker hash differs", "TERMINAL_PUBLICATION")
            except Exception:
                # Publication may fail after the final hard link makes authority
                # visible. Authenticate that boundary and terminalize this run.
                visible = _optional_regular(workspace, governed["authority_marker_final"])
                if visible is not None:
                    require(visible[0] == marker_raw,
                            "visible authority marker differs", "EVIDENCE_CONFLICT")
                    _normal_failure(workspace, request, marker_raw, marker_sha,
                                    "TERMINAL_PUBLICATION")
                raise
            try:
                parent_fd = workspace.bind_absent_child_directory(
                    "services/api", os.path.basename(governed["destination_parent"]), 0o700)
                try:
                    snapshot_name = os.path.basename(governed["archive_snapshot"])
                    snapshot_fd = os.open(snapshot_name, os.O_RDWR | os.O_CREAT | os.O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                                          0o600, dir_fd=parent_fd)
                    try:
                        copy_authenticated_descriptor(
                            archive_fd, snapshot_fd, REAL_ARCHIVE_POLICY.compressed_bytes,
                            REAL_ARCHIVE_POLICY.compressed_sha256,
                        )
                        snapshot_parse_fd = os.dup(snapshot_fd)
                        try:
                            snapshot_raw = read_all(
                                snapshot_parse_fd, REAL_ARCHIVE_POLICY.compressed_bytes + 1)
                            entries = validate_archive(snapshot_raw, REAL_ARCHIVE_POLICY)
                        finally:
                            os.close(snapshot_parse_fd)
                    finally:
                        os.close(snapshot_fd)
                    temp_name = os.path.basename(governed["temporary_root"])
                    os.mkdir(temp_name, 0o700, dir_fd=parent_fd)
                    temp_fd = _open_dir_at(parent_fd, temp_name)
                    try:
                        extract_entries(temp_fd, entries)
                        os.fchmod(temp_fd, 0o755)
                        os.fsync(temp_fd)
                    finally:
                        os.close(temp_fd)
                    manifest = build_manifest(entries, REAL_ARCHIVE_POLICY.compressed_sha256, governed["destination_root"])
                    manifest_parent, manifest_final = workspace.parent(governed["manifest_final"])
                    atomic_publish_json(manifest_parent, os.path.basename(governed["manifest_pending"]),
                                        manifest_final, manifest)
                    destination_name = os.path.basename(governed["destination_root"])
                    rename_exclusive(parent_fd, temp_name, destination_name)
                    destination_fd = _open_dir_at(parent_fd, destination_name)
                    try:
                        require(enumerate_tree(destination_fd) == manifest["entries"], "committed tree differs", "DESTINATION_AUTHENTICATION")
                    finally:
                        os.close(destination_fd)
                    os.unlink(snapshot_name, dir_fd=parent_fd)
                    os.fsync(parent_fd)
                    manifest_raw = canonical_json(manifest)
                    receipt = {
                        "archive": request["bindings"]["archive"],
                        "artifact": "PMO1_phase_A_runtime_construction_v7_filesystem_receipt",
                        "authority": "filesystem_identity_only_no_constructed_runtime_execution_private_data_or_investment_action",
                        "destination": {
                            "executable_bytes": REAL_ARCHIVE_POLICY.executable_bytes,
                            "executable_mode": "0755",
                            "executable_path": request["bindings"]["archive_executable"]["destination_path"],
                            "executable_sha256": REAL_ARCHIVE_POLICY.executable_sha256,
                            "root": governed["destination_root"], "root_mode": "0755",
                        },
                        "execution_claims": {"compatibility_observed": False, "constructed_runtime_executed": False,
                                             "interpreter_version_observed": False},
                        "marker_sha256": marker_sha,
                        "run_id": RUN_ID,
                        "schema_version": "1.0",
                        "status": "FILESYSTEM_CONSTRUCTION_COMPLETE",
                        "tree_manifest": {"bytes": len(manifest_raw), "entries": len(manifest["entries"]),
                                          "path": governed["manifest_final"], "sha256": sha256_bytes(manifest_raw)},
                    }
                    atomic_publish_json(docs_fd, os.path.basename(governed["success_receipt_pending"]),
                                        os.path.basename(governed["success_receipt_final"]), receipt)
                    return 0
                finally:
                    pass
            except Exception as exc:
                # Authority is visibly consumed. Preserve construction evidence and
                # publish only terminal failure evidence; never retry extraction.
                code = exc.code if isinstance(exc, ConstructionError) else "CONSTRUCTION_IO"
                _normal_failure(workspace, request, marker_raw, marker_sha, code)
                raise
        finally:
            os.close(archive_fd)
    finally:
        pass


def _failure_receipt(workspace: BoundWorkspace, request: Mapping[str, Any], marker_sha: str,
                     error_code: str) -> Dict[str, Any]:
    governed = request["governed_paths"]
    order = ["destination_parent", "destination_root", "temporary_root", "archive_snapshot",
             "manifest_final", "success_receipt_final", "failure_receipt_final"]
    snapshot = []
    for sequence, key in enumerate(order, 1):
        relative = governed[key]
        try:
            parent, name = workspace.parent(relative)
            try:
                observed = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if stat.S_ISREG(observed.st_mode): result = "PRESENT_REGULAR"
                elif stat.S_ISDIR(observed.st_mode): result = "PRESENT_DIRECTORY"
                elif stat.S_ISLNK(observed.st_mode): result = "PRESENT_SYMLINK"
                else: result = "PRESENT_OTHER"
                observed_error = None
            except FileNotFoundError:
                result, observed_error = "ABSENT", None
        except FileNotFoundError:
            result, observed_error = "ABSENT", None
        except ConstructionError:
            result, observed_error = "LOOKUP_ERROR", "UNKNOWN"
        except OSError as exc:
            result = "LOOKUP_ERROR"
            observed_error = errno.errorcode.get(exc.errno, "UNKNOWN")
            if observed_error not in {"EACCES", "EIO", "ELOOP", "ENAMETOOLONG", "ENOTDIR", "ESTALE"}:
                observed_error = "UNKNOWN"
        snapshot.append({"error_code": observed_error, "path": relative, "result": result, "sequence": sequence})
    return {
        "artifact": "PMO1_phase_A_runtime_construction_v7_failure_receipt",
        "authority": "zero_action_terminal_evidence_only",
        "error_code": error_code,
        "marker_sha256": marker_sha,
        "ordered_path_snapshot": snapshot,
        "orphan_pending_hashes": {"authority_marker_pending": None, "failure_receipt_pending": None,
                                   "manifest_pending": None, "success_receipt_pending": None},
        "run_id": RUN_ID, "schema_version": "1.0", "status": "FAILED",
    }


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ConstructionError as exc:
        print("%s: %s" % (exc.code, exc), file=sys.stderr)
        raise SystemExit(1)
