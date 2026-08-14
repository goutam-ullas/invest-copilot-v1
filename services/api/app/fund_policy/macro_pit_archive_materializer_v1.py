"""Offline, bounded materialization of exact macro PIT archive members."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import ctypes
import errno
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.fund_policy.alfred_v4_failure_diagnostic import (
    Base64DecodedStream,
    DiagnosticError,
    ENTRY_METADATA_KEYS,
    FileJSONReader,
    MAX_FIELD_NAME_BYTES,
    PAYLOAD_KEY_ORDER,
)
from app.fund_policy.macro_pit_admission_v1 import PayloadBinding, load_bound_lineage_plan
from app.fund_policy.raw_source_archive import AUTHORITY, content_hash


class MaterializationError(RuntimeError):
    """The package or requested publication differs from its exact contract."""


AUTHORITY_CLOSURE = {
    "strategy_outcome_access": False,
    "database_access": False,
    "network_access": False,
    "allocation_deployment_orders_or_trades": False,
}
SELECTED_CLASSES = frozenset({"metadata", "output_type_1"})
HASH_RE = re.compile(r"[0-9a-f]{64}")
REVIEW_ARTIFACT = "macro_pit_archive_materializer_v1_implementation_independent_review"
RUN_STATE_ARTIFACT = "macro_pit_archive_materializer_v1_run_state"


@dataclass(frozen=True)
class PackageContract:
    file_sha256: str
    file_bytes: int
    manifest_hash: str
    payload_count: int
    total_content_length: int


@dataclass(frozen=True)
class ExtractionPlan:
    bindings: tuple[PayloadBinding, ...]

    @property
    def expected(self) -> Mapping[str, tuple[str, int | None, str]]:
        result: dict[str, tuple[str, int | None, str]] = {}
        for item in self.bindings:
            result[item.logical_name] = (item.body_sha256, item.content_length, "payload")
            result[item.sidecar_name] = (item.sidecar_sha256, None, "sidecar")
        return result


def canonical_bytes(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True,
                          separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeError) as exc:
        raise MaterializationError("artifact is not canonical JSON") from exc


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1_048_576):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_parent(path: Path) -> None:
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _unlink_created(path: Path, created: bool) -> None:
    if not created:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _rename_exclusive(source: Path, target: Path) -> None:
    """Use the macOS kernel's atomic no-replace rename primitive."""

    libc = ctypes.CDLL(None, use_errno=True)
    renameatx_np = getattr(libc, "renameatx_np", None)
    if renameatx_np is None:
        raise MaterializationError("atomic exclusive directory publication is unsupported")
    renameatx_np.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                             ctypes.c_char_p, ctypes.c_uint]
    renameatx_np.restype = ctypes.c_int
    if renameatx_np(-2, os.fsencode(source), -2, os.fsencode(target), 0x00000004) != 0:
        supplied_errno = ctypes.get_errno()
        if supplied_errno in (errno.EEXIST, errno.ENOTEMPTY):
            raise MaterializationError("exclusive publication target already exists")
        raise OSError(supplied_errno, os.strerror(supplied_errno), str(target))


def validate_implementation_review(
    raw: bytes,
    reviewed_files: Mapping[str, str],
    imported_helpers: Mapping[str, str],
) -> None:
    """Authenticate a canonical clean review against exact code/helper hashes."""

    try:
        review = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MaterializationError("implementation review is not JSON") from exc
    expected_keys = {
        "artifact", "schema_version", "reviewed_files", "imported_helpers",
        "severity_counts", "findings", "verdict",
    }
    if (not isinstance(review, dict) or set(review) != expected_keys
            or raw != canonical_bytes(review)
            or review["artifact"] != REVIEW_ARTIFACT
            or review["schema_version"] != "1.0"
            or review["reviewed_files"] != dict(reviewed_files)
            or review["imported_helpers"] != dict(imported_helpers)
            or review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
            or review["findings"] != [] or review["verdict"] != "pass"):
        raise MaterializationError("implementation review binding or verdict differs")
    for mapping in (reviewed_files, imported_helpers):
        if not mapping or any(not isinstance(path, str) or HASH_RE.fullmatch(digest) is None
                              for path, digest in mapping.items()):
            raise MaterializationError("implementation review hash mapping differs")


def claim_run_state(path: Path, identity: Mapping[str, Any]) -> bool:
    """Durably claim a run once; return False only for the exact prior claim."""

    body = {"artifact": RUN_STATE_ARTIFACT, "schema_version": "1.0",
            "status": "RUNNING", "identity": dict(identity)}
    raw = canonical_bytes(body)
    created = False
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        _fsync_parent(path)
        return True
    except FileExistsError:
        info = os.lstat(path)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size != len(raw)):
            raise MaterializationError("run state differs from the exact consumed authority")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source:
            supplied = source.read(len(raw) + 1)
        if supplied != raw:
            raise MaterializationError("run state differs from the exact consumed authority")
        return False
    except BaseException:
        _unlink_created(path, created)
        raise


def _wrapper_payload_hash(path: Path, supplied: str) -> str:
    marker = b',"package_payload_hash":"' + supplied.encode("ascii") + b'"'
    offset = -1
    consumed = 0
    overlap = b""
    with path.open("rb") as source:
        while chunk := source.read(1_048_576):
            searchable = overlap + chunk
            position = searchable.find(marker)
            if position >= 0:
                candidate = consumed - len(overlap) + position
                if offset >= 0 and candidate != offset:
                    raise MaterializationError("package payload hash marker is ambiguous")
                offset = candidate
            overlap = searchable[-(len(marker) - 1):]
            consumed += len(chunk)
    if offset < 0:
        raise MaterializationError("package payload hash marker is absent")
    digest = hashlib.sha256()
    size = path.stat().st_size
    with path.open("rb") as source:
        remaining = offset
        while remaining:
            chunk = source.read(min(1_048_576, remaining))
            if not chunk:
                raise MaterializationError("package is truncated before payload hash")
            digest.update(chunk)
            remaining -= len(chunk)
        source.seek(len(marker), os.SEEK_CUR)
        remaining = size - offset - len(marker) - 1
        while remaining:
            chunk = source.read(min(1_048_576, remaining))
            if not chunk:
                raise MaterializationError("package is truncated after payload hash")
            digest.update(chunk)
            remaining -= len(chunk)
        if source.read(1) != b"\n" or source.read(1):
            raise MaterializationError("package terminal newline differs")
    return digest.hexdigest()


def bound_extraction_plan(bundle_bytes: bytes) -> ExtractionPlan:
    lineage = load_bound_lineage_plan(bundle_bytes)
    selected = tuple(item for item in lineage.bindings if item.class_id in SELECTED_CLASSES)
    return _validated_plan(selected)


def synthetic_extraction_plan(bindings: Sequence[PayloadBinding]) -> ExtractionPlan:
    if not bindings or any(not item.logical_name.startswith("synthetic.") for item in bindings):
        raise MaterializationError("synthetic plan identity differs")
    return _validated_plan(tuple(bindings))


def _validated_plan(bindings: tuple[PayloadBinding, ...]) -> ExtractionPlan:
    if not bindings or any(item.class_id not in SELECTED_CLASSES for item in bindings):
        raise MaterializationError("extraction classes differ")
    names: list[str] = []
    pass_hashes: dict[tuple[str, str, str], tuple[str, int]] = {}
    for item in bindings:
        if item.pass_number not in (1, 2):
            raise MaterializationError("pass identity differs")
        for name, digest in ((item.logical_name, item.body_sha256),
                             (item.sidecar_name, item.sidecar_sha256)):
            if Path(name).name != name or not name.isascii() or HASH_RE.fullmatch(digest) is None:
                raise MaterializationError("unsafe extraction binding")
            names.append(name)
        if item.sidecar_name != item.logical_name + ".metadata.json" or item.content_length < 0:
            raise MaterializationError("sidecar or length binding differs")
        neutral = re.sub(r"pass-[12]\.", "pass-N.", item.logical_name, count=1)
        key = (item.series_id, item.class_id, neutral)
        prior = pass_hashes.setdefault(key, (item.body_sha256, item.content_length))
        if prior != (item.body_sha256, item.content_length):
            raise MaterializationError("pass payload equality differs")
    if len(names) != len(set(names)):
        raise MaterializationError("extraction names are not unique")
    if any(sum(1 for item in bindings if (item.series_id, item.class_id,
           re.sub(r"pass-[12]\.", "pass-N.", item.logical_name, count=1)) == key) != 2
           for key in pass_hashes):
        raise MaterializationError("both exact passes are required")
    return ExtractionPlan(bindings)


def _metadata_hash(metadata: Mapping[str, Any]) -> str:
    return content_hash({key: metadata[key] for key in ENTRY_METADATA_KEYS
                         if key != "archive_entry_hash"})


def _copy_stream(stream: Base64DecodedStream, target: Path) -> None:
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb", closefd=False) as output:
            while True:
                if stream.position < len(stream.buffer):
                    output.write(stream.buffer[stream.position:])
                    stream.position = len(stream.buffer)
                if stream.finished:
                    break
                stream._fill()
            output.flush()
            os.fsync(output.fileno())
    finally:
        os.close(descriptor)


def _read_entry(reader: FileJSONReader, expected_metadata: Mapping[str, Any],
                selected: Mapping[str, tuple[str, int | None, str]], stage: Path) -> str:
    reader.expect(b"{")
    metadata: dict[str, Any] = {}
    stream: Base64DecodedStream | None = None
    for index, expected_key in enumerate(PAYLOAD_KEY_ORDER):
        if index:
            reader.expect(b",")
        key = reader.read_string(MAX_FIELD_NAME_BYTES)
        if key != expected_key:
            raise MaterializationError("package payload key order differs")
        reader.expect(b":")
        if key == "response_base64":
            stream = Base64DecodedStream(reader)
            name = metadata.get("logical_payload_name")
            if name in selected:
                _copy_stream(stream, stage / str(name))
            else:
                stream.drain()
        else:
            metadata[key] = reader.read_value()
    reader.expect(b"}")
    if stream is None or set(metadata) != ENTRY_METADATA_KEYS or metadata != dict(expected_metadata):
        raise MaterializationError("package entry differs from manifest")
    if metadata["content_length"] != stream.decoded_bytes or metadata["payload_sha256"] != stream.digest.hexdigest():
        raise MaterializationError("package payload hash or length differs")
    if metadata["archive_entry_hash"] != _metadata_hash(metadata):
        raise MaterializationError("archive-entry hash differs")
    name = metadata["logical_payload_name"]
    if name in selected:
        wanted_hash, wanted_length, _kind = selected[name]
        if stream.digest.hexdigest() != wanted_hash or (wanted_length is not None and stream.decoded_bytes != wanted_length):
            raise MaterializationError("bundle payload or sidecar binding differs")
    return str(name)


def _verify_manifest(manifest: Mapping[str, Any], contract: PackageContract) -> list[Mapping[str, Any]]:
    unsigned = {key: value for key, value in manifest.items() if key != "manifest_hash"}
    payloads = manifest.get("payloads")
    if (manifest.get("manifest_hash") != contract.manifest_hash
            or content_hash(unsigned) != contract.manifest_hash
            or manifest.get("payload_count") != contract.payload_count
            or manifest.get("total_content_length") != contract.total_content_length
            or manifest.get("historical_pit_authority") is not False
            or manifest.get("authority") != AUTHORITY
            or not isinstance(payloads, list) or len(payloads) != contract.payload_count):
        raise MaterializationError("sealed manifest differs")
    names = [item.get("logical_payload_name") for item in payloads if isinstance(item, dict)]
    if len(names) != len(payloads) or len(names) != len(set(names)) or names != sorted(names):
        raise MaterializationError("manifest name universe differs")
    return payloads


def _private_manifest_body(root: Path, plan: ExtractionPlan, package_hash: str,
                           manifest_hash: str) -> dict[str, Any]:
    files = []
    for name, (expected_hash, expected_length, kind) in sorted(plan.expected.items()):
        path = root / name
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise MaterializationError("materialized file type or mode differs")
        supplied_hash = sha256_file(path)
        supplied_length = info.st_size
        if supplied_hash != expected_hash or (expected_length is not None and supplied_length != expected_length):
            raise MaterializationError("materialized file differs")
        files.append({"kind": kind, "logical_name": name, "sha256": supplied_hash,
                      "bytes": supplied_length})
    return {"artifact": "macro_pit_archive_materialization_private_manifest",
            "schema_version": "1.0", "package_sha256": package_hash,
            "package_manifest_sha256": manifest_hash, "files": files,
            "authority": AUTHORITY_CLOSURE}


def _write_private_manifest(stage: Path, plan: ExtractionPlan, package_hash: str,
                            manifest_hash: str) -> tuple[str, int]:
    body = _private_manifest_body(stage, plan, package_hash, manifest_hash)
    raw = canonical_bytes(body)
    path = stage / "materialization-manifest.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb", closefd=False) as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
    finally:
        os.close(descriptor)
    return hashlib.sha256(raw).hexdigest(), len(raw)


def _validate_tree(stage: Path, expected: set[str]) -> None:
    root_info = os.lstat(stage)
    if not stat.S_ISDIR(root_info.st_mode) or stat.S_IMODE(root_info.st_mode) != 0o700:
        raise MaterializationError("private root mode differs")
    entries = list(os.scandir(stage))
    if {item.name for item in entries} != expected | {"materialization-manifest.json"}:
        raise MaterializationError("materialized name universe differs")
    for item in entries:
        info = item.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or item.is_symlink():
            raise MaterializationError("materialized type or mode differs")


def _validated_private_manifest(final_root: Path, plan: ExtractionPlan,
                                contract: PackageContract) -> tuple[str, int]:
    _validate_tree(final_root, set(plan.expected))
    manifest_path = final_root / "materialization-manifest.json"
    info = os.lstat(manifest_path)
    if info.st_size > 16 * 1024 * 1024:
        raise MaterializationError("private manifest resource limit exceeded")
    raw = manifest_path.read_bytes()
    expected = canonical_bytes(_private_manifest_body(final_root, plan, contract.file_sha256,
                                                       contract.manifest_hash))
    if raw != expected:
        raise MaterializationError("private manifest binding differs")
    return hashlib.sha256(raw).hexdigest(), len(raw)


def _receipt_body(plan: ExtractionPlan, contract: PackageContract,
                  private_hash: str, private_bytes: int) -> dict[str, Any]:
    return {"artifact": "macro_pit_archive_materialization_public_receipt",
            "schema_version": "1.0", "status": "COMPLETED",
            "package_sha256": contract.file_sha256,
            "package_manifest_sha256": contract.manifest_hash,
            "private_manifest_sha256": private_hash,
            "private_manifest_bytes": private_bytes,
            "materialized_file_count": len(plan.expected),
            "authority": AUTHORITY_CLOSURE}


def _publish_receipt(public_receipt: Path, receipt: Mapping[str, Any]) -> None:
    if public_receipt.exists() or public_receipt.is_symlink():
        info = os.lstat(public_receipt)
        expected = canonical_bytes(receipt)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size != len(expected)):
            raise MaterializationError("public receipt already exists with different bytes")
        with os.fdopen(os.open(public_receipt, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source:
            supplied = source.read(len(expected) + 1)
        if supplied == expected:
            return
        raise MaterializationError("public receipt already exists with different bytes")
    temp_receipt = public_receipt.with_name("." + public_receipt.name + ".pending")
    created = False
    try:
        descriptor = os.open(temp_receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as output:
            output.write(canonical_bytes(receipt))
            output.flush()
            os.fsync(output.fileno())
        _rename_exclusive(temp_receipt, public_receipt)
        created = False
        _fsync_parent(public_receipt)
    except BaseException:
        _unlink_created(temp_receipt, created)
        raise


def recover_publication(final_root: Path, public_receipt: Path, plan: ExtractionPlan,
                        contract: PackageContract) -> dict[str, Any]:
    """Publish a missing receipt using only an exact, validated final root."""

    private_hash, private_bytes = _validated_private_manifest(final_root, plan, contract)
    receipt = _receipt_body(plan, contract, private_hash, private_bytes)
    _publish_receipt(public_receipt, receipt)
    return receipt


def materialize_package(package_path: Path, final_root: Path, public_receipt: Path,
                        plan: ExtractionPlan, contract: PackageContract) -> dict[str, Any]:
    """Validate one package and atomically publish its exact selected universe."""
    if final_root.exists() or final_root.is_symlink() or public_receipt.exists() or public_receipt.is_symlink():
        raise MaterializationError("one-shot output already exists")
    if package_path.stat().st_size != contract.file_bytes or sha256_file(package_path) != contract.file_sha256:
        raise MaterializationError("package file binding differs")
    stage = final_root.with_name("." + final_root.name + ".pending")
    if stage.exists() or stage.is_symlink():
        raise MaterializationError("staging path already exists")
    stage_created = False
    stage.mkdir(mode=0o700, parents=False)
    stage_created = True
    try:
        with package_path.open("rb") as source:
            reader = FileJSONReader(source)
            reader.expect(b'{"artifact":')
            if reader.read_value() != "fund_raw_source_archive_package":
                raise MaterializationError("package artifact differs")
            reader.expect(b',"manifest":')
            manifest = reader.read_value(64 * 1024 * 1024)
            if not isinstance(manifest, dict):
                raise MaterializationError("manifest is not an object")
            manifest_entries = _verify_manifest(manifest, contract)
            reader.expect(b',"package_payload_hash":')
            package_payload_hash = reader.read_value()
            if HASH_RE.fullmatch(package_payload_hash or "") is None:
                raise MaterializationError("package payload hash differs")
            reader.expect(b',"package_version":"fund-raw-source-archive-package:v1","payloads":[')
            seen: list[str] = []
            for index, metadata in enumerate(manifest_entries):
                if index:
                    reader.expect(b",")
                if not isinstance(metadata, dict):
                    raise MaterializationError("manifest entry is not an object")
                seen.append(_read_entry(reader, metadata, plan.expected, stage))
            reader.expect(b'],"schema_version":"1.0"}\n')
            if reader.read_byte() is not None:
                raise MaterializationError("package has trailing bytes")
        if seen != [item["logical_payload_name"] for item in manifest_entries]:
            raise MaterializationError("package name universe differs")
        if set(plan.expected) - set(seen):
            raise MaterializationError("bundle-declared member is absent")
        if _wrapper_payload_hash(package_path, package_payload_hash) != package_payload_hash:
            raise MaterializationError("package payload hash differs")
        private_hash, private_bytes = _write_private_manifest(stage, plan, contract.file_sha256,
                                                               contract.manifest_hash)
        _validate_tree(stage, set(plan.expected))
        directory_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        _rename_exclusive(stage, final_root)
        stage_created = False
        _fsync_parent(final_root)
        receipt = _receipt_body(plan, contract, private_hash, private_bytes)
        _publish_receipt(public_receipt, receipt)
        return receipt
    except BaseException as exc:
        if stage_created and stage.exists() and not stage.is_symlink():
            shutil.rmtree(stage)
        if isinstance(exc, MaterializationError):
            raise
        raise MaterializationError("offline materialization failed closed") from exc
