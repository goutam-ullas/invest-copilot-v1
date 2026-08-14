"""Concrete, dormant harness for the authenticated wheel pre-run inventory.

Importing this module and calling ``main`` perform no filesystem or process I/O.
Live capabilities are reached only through explicit, injected facades after a
separately governed run authority has been supplied.
Production activation requires a successor implementation binding an exact
owner-accepted run artifact; this construction has no production run path.
"""

from __future__ import annotations

from dataclasses import dataclass
import errno
import hashlib
import json
import os
import stat
from typing import Any, Protocol

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import canonical_bytes
from scripts.authenticated_wheel_prerun_live_adapter_v3 import (
    FileIdentity,
    RUNTIME_FIXED_ARGV,
    VerifiedExecutionRequest,
)


ACCEPTANCE_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-harness-v4-owner-acceptance-2026-08-10.json"
ACCEPTANCE_SHA256 = "6252a0fe57107c3a9f9927d58182964482c25583cb9e983f1d2971ee7ac839a9"
CONFIG_PATH = "services/api/config/fund_execution/pilot_project_owner_wheel_prerun_inventory_v3.json"
CONFIG_SHA256 = "ff78bd158654311630104b1a681a468f4a2b5287433d39dc4f5032fcbb79ddae"
TRUSTED_CONSTRUCTION_ACCEPTANCE_SHA256 = ACCEPTANCE_SHA256
TRUSTED_CONFIG_SHA256 = CONFIG_SHA256
TRUSTED_MODE = "hash_only"
TRUSTED_NONCE_DOMAIN = "fund-authenticated-wheel-prerun-v4-hash-only-binding"
TRUSTED_RUN_ID = "pilot-project_owner-wheel-prerun-v4-hash-only-001"
TRUSTED_NONCE = "1b90a484595b490e7bd1d906690aae7a24e570d248f4672b982b1fceb7b5889f"
OUTPUT_ROOT = "docs/fund/private/authenticated-wheel-prerun-v4"
RUNTIME_EXECUTABLE_PATH = "/opt/homebrew/bin/python3.13"
HASH_EVIDENCE_LEAF = "runtime-hash-preflight.json"
HASH_EVIDENCE_STAGE_LEAF = ".runtime-hash-preflight.json.stage"
TERMINAL_RECEIPT_LEAF = "terminal-receipt.json"
TERMINAL_RECEIPT_STAGE_LEAF = ".terminal-receipt.json.stage"
SCHEMA_VERSION = "4.0"
MAX_RECEIPT_BYTES = 65536
MAX_EXECUTABLE_BYTES = 64 * 1024 * 1024


class HarnessError(Exception):
    code = "HARNESS_ERROR"

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}")


class RunAuthorityAbsent(HarnessError):
    code = "RUN_AUTHORITY_ABSENT"


class RunAuthorityInvalid(HarnessError):
    code = "RUN_AUTHORITY_INVALID"


class RunAuthorityExhausted(HarnessError):
    code = "RUN_AUTHORITY_EXHAUSTED"


class AuthorityConsumptionError(HarnessError):
    code = "AUTHORITY_CONSUMPTION_FAILED"

    def __init__(
        self,
        stage: str,
        possibly_consumed: bool,
        original: BaseException,
        cleanup_failures: tuple[str, ...] = (),
    ) -> None:
        if stage not in {"PRE_CREATE", "POST_CREATE", "POST_CREATE_DURABILITY"}:
            raise HarnessError("authority failure stage differs")
        if type(possibly_consumed) is not bool:
            raise HarnessError("authority consumption state differs")
        self.stage = stage
        self.possibly_consumed = possibly_consumed
        self.original = original
        self.cleanup_failures = cleanup_failures
        cleanup = ",".join(cleanup_failures) if cleanup_failures else "none"
        super().__init__(
            f"stage={stage};possibly_consumed={str(possibly_consumed).lower()};"
            f"original={type(original).__name__};cleanup={cleanup}"
        )


class PathPolicyError(HarnessError):
    code = "PATH_POLICY_VIOLATION"


class FileTypeError(HarnessError):
    code = "FILE_TYPE_INVALID"


class FileIdentityError(HarnessError):
    code = "FILE_IDENTITY_CHANGED"


class ReadLimitError(HarnessError):
    code = "READ_LIMIT_EXCEEDED"


class PublicationError(HarnessError):
    code = "PUBLICATION_FAILED"


class RuntimeExecutionError(HarnessError):
    code = "RUNTIME_EXECUTION_FAILED"


def _ascii(value: Any, label: str) -> str:
    if type(value) is not str or not value or not value.isascii():
        raise RunAuthorityInvalid(f"{label} must be non-empty ASCII")
    return value


def _sha256(value: Any, label: str) -> str:
    value = _ascii(value, label)
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise RunAuthorityInvalid(f"{label} must be lowercase SHA-256")
    return value


def _leaf(value: Any, label: str) -> str:
    value = _ascii(value, label)
    if value in {".", ".."} or "/" in value or "\\" in value:
        raise PathPolicyError(f"{label} must be one path component")
    return value


def _identity(value: Any) -> FileIdentity:
    required = ("st_mode", "st_size", "st_dev", "st_ino", "st_mtime_ns", "st_ctime_ns")
    if any(not hasattr(value, field) for field in required):
        raise HarnessError("stat result contract violated")
    return FileIdentity(
        mode=value.st_mode,
        size=value.st_size,
        device=value.st_dev,
        inode=value.st_ino,
        mtime_ns=value.st_mtime_ns,
        ctime_ns=value.st_ctime_ns,
    )


def _derive_binding_nonce(run_id: str) -> str:
    """Test-only reproduction of the algorithm used once to compile the nonce."""
    run_id = _ascii(run_id, "run id")
    return hashlib.sha256(canonical_bytes({
        "acceptance_sha256": TRUSTED_CONSTRUCTION_ACCEPTANCE_SHA256,
        "config_sha256": TRUSTED_CONFIG_SHA256,
        "domain": TRUSTED_NONCE_DOMAIN,
        "mode": TRUSTED_MODE,
        "run_id": run_id,
    })).hexdigest()


@dataclass(frozen=True)
class RunBinding:
    run_id: str
    nonce: str
    acceptance_sha256: str
    config_sha256: str
    mode: str

    def validate(self) -> None:
        run_id = _ascii(self.run_id, "run id")
        nonce = _sha256(self.nonce, "nonce")
        acceptance = _sha256(self.acceptance_sha256, "acceptance hash")
        config = _sha256(self.config_sha256, "config hash")
        if acceptance != TRUSTED_CONSTRUCTION_ACCEPTANCE_SHA256:
            raise RunAuthorityInvalid("acceptance hash differs from compiled trust")
        if config != TRUSTED_CONFIG_SHA256:
            raise RunAuthorityInvalid("config hash differs from compiled trust")
        if self.mode != TRUSTED_MODE:
            raise RunAuthorityInvalid("mode differs from compiled trust")
        if run_id != TRUSTED_RUN_ID:
            raise RunAuthorityInvalid("run id differs from compiled trust")
        if nonce != TRUSTED_NONCE:
            raise RunAuthorityInvalid("nonce differs from compiled trust")


class PosixReadSyscalls(Protocol):
    def lstat(self, path: str) -> Any: ...
    def open(self, path: str, flags: int, mode: int = 0) -> int: ...
    def fstat(self, descriptor: int) -> Any: ...
    def read(self, descriptor: int, size: int) -> bytes: ...
    def close(self, descriptor: int) -> None: ...


class OsReadSyscalls:
    """Production syscall facade. Its constructor is inert."""

    def lstat(self, path: str) -> Any:
        return os.lstat(path)

    def open(self, path: str, flags: int, mode: int = 0) -> int:
        return os.open(path, flags, mode)

    def fstat(self, descriptor: int) -> Any:
        return os.fstat(descriptor)

    def read(self, descriptor: int, size: int) -> bytes:
        return os.read(descriptor, size)

    def close(self, descriptor: int) -> None:
        os.close(descriptor)


class PosixLowLevelReadOperations:
    """Exact-path, no-follow regular-file reader for the v3 adapter."""

    def __init__(self, syscalls: PosixReadSyscalls, binding: RunBinding):
        binding.validate()
        self._syscalls = syscalls
        self._binding = binding

    def _validate(self) -> None:
        self._binding.validate()

    def lstat(self, path: str) -> FileIdentity:
        self._validate()
        return _identity(self._syscalls.lstat(path))

    def open_no_follow(self, path: str) -> object:
        self._validate()
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
        return self._syscalls.open(path, flags, 0)

    def fstat(self, handle: object) -> FileIdentity:
        self._validate()
        if type(handle) is not int or handle < 0:
            raise HarnessError("file descriptor contract violated")
        return _identity(self._syscalls.fstat(handle))

    def read(self, handle: object, size: int) -> bytes:
        self._validate()
        if type(handle) is not int or handle < 0:
            raise HarnessError("file descriptor contract violated")
        if type(size) is not int or size <= 0:
            raise HarnessError("read size contract violated")
        raw = self._syscalls.read(handle, size)
        if type(raw) is not bytes or len(raw) > size:
            raise HarnessError("read result contract violated")
        return raw

    def close(self, handle: object) -> None:
        self._validate()
        if type(handle) is not int or handle < 0:
            raise HarnessError("file descriptor contract violated")
        self._syscalls.close(handle)


class DurableFileSyscalls(Protocol):
    def open_exclusive(self, directory: str, leaf: str) -> object: ...
    def write_all(self, handle: object, raw: bytes) -> None: ...
    def fsync_file(self, handle: object) -> None: ...
    def close(self, handle: object) -> None: ...
    def fsync_directory(self, directory: str) -> None: ...
    def rename_no_replace(self, directory: str, source: str, destination: str) -> None: ...
    def unlink(self, directory: str, leaf: str) -> None: ...


@dataclass(frozen=True)
class _OwnedFileHandle:
    file_descriptor: int
    directory_descriptor: int


class OsDurableFileSyscalls:
    """Owned-directory, no-follow durable operations with no enumeration."""

    @staticmethod
    def _open_owned_directory(directory: str) -> int:
        if directory != OUTPUT_ROOT:
            raise PathPolicyError("durable directory differs from compiled root")
        descriptor = os.open(
            directory, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY
        )
        try:
            details = os.fstat(descriptor)
            if (
                not stat.S_ISDIR(details.st_mode)
                or details.st_uid != os.geteuid()
                or details.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            ):
                raise PathPolicyError("durable directory is not exclusively owner-controlled")
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def open_exclusive(self, directory: str, leaf: str) -> object:
        leaf = _leaf(leaf, "durable file")
        directory_descriptor = self._open_owned_directory(directory)
        try:
            file_descriptor = os.open(
                leaf,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory_descriptor,
            )
            return _OwnedFileHandle(file_descriptor, directory_descriptor)
        except BaseException:
            os.close(directory_descriptor)
            raise

    def write_all(self, handle: object, raw: bytes) -> None:
        if type(handle) is not _OwnedFileHandle or type(raw) is not bytes:
            raise PublicationError("durable write contract violated")
        offset = 0
        while offset < len(raw):
            written = os.write(handle.file_descriptor, raw[offset:])
            if type(written) is not int or written <= 0:
                raise PublicationError("durable write made no progress")
            offset += written

    def fsync_file(self, handle: object) -> None:
        if type(handle) is not _OwnedFileHandle:
            raise PublicationError("durable handle contract violated")
        os.fsync(handle.file_descriptor)

    def close(self, handle: object) -> None:
        if type(handle) is not _OwnedFileHandle:
            raise PublicationError("durable handle contract violated")
        try:
            os.close(handle.file_descriptor)
        finally:
            os.close(handle.directory_descriptor)

    def fsync_directory(self, directory: str) -> None:
        descriptor = self._open_owned_directory(directory)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def rename_no_replace(self, directory: str, source: str, destination: str) -> None:
        source = _leaf(source, "staging path")
        destination = _leaf(destination, "destination path")
        descriptor = self._open_owned_directory(directory)
        try:
            os.link(
                source,
                destination,
                src_dir_fd=descriptor,
                dst_dir_fd=descriptor,
                follow_symlinks=False,
            )
            os.unlink(source, dir_fd=descriptor)
        finally:
            os.close(descriptor)

    def unlink(self, directory: str, leaf: str) -> None:
        leaf = _leaf(leaf, "durable file")
        descriptor = self._open_owned_directory(directory)
        try:
            os.unlink(leaf, dir_fd=descriptor)
        except FileNotFoundError:
            pass
        finally:
            os.close(descriptor)


class DurableOneShotAuthority:
    """Consumes one exact authority through an exclusive durable receipt."""

    def __init__(self, filesystem: DurableFileSyscalls, output_root: str, binding: RunBinding):
        if output_root != OUTPUT_ROOT:
            raise PathPolicyError("output root differs from compiled root")
        binding.validate()
        self._filesystem = filesystem
        self._root = output_root
        self._binding = binding

    @property
    def binding(self) -> RunBinding:
        return self._binding

    def consume(self, run_id: str, nonce: str) -> bool:
        self._binding.validate()
        if run_id != self._binding.run_id or nonce != self._binding.nonce:
            raise RunAuthorityInvalid("run identity differs")
        leaf = _leaf(f"authority-{hashlib.sha256(run_id.encode()).hexdigest()}.json", "receipt")
        receipt = canonical_bytes({
            "artifact": "fund_authenticated_wheel_inventory_prerun_v4_authority_receipt",
            "compiled_bindings": {
                "construction_acceptance_sha256": TRUSTED_CONSTRUCTION_ACCEPTANCE_SHA256,
                "mode": TRUSTED_MODE,
                "nonce": TRUSTED_NONCE,
                "run_id": TRUSTED_RUN_ID,
                "v3_config_sha256": TRUSTED_CONFIG_SHA256,
            },
            "nonce_sha256": hashlib.sha256(nonce.encode()).hexdigest(),
            "run_id": run_id,
            "schema_version": SCHEMA_VERSION,
            "status": "CONSUMED",
        })
        if len(receipt) > MAX_RECEIPT_BYTES:
            raise ReadLimitError("authority receipt exceeds limit")
        try:
            handle = self._filesystem.open_exclusive(self._root, leaf)
        except FileExistsError:
            return False
        except BaseException as original:
            raise AuthorityConsumptionError(
                "PRE_CREATE", False, original
            ) from original

        primary: BaseException | None = None
        cleanup_failures: list[str] = []
        try:
            self._filesystem.write_all(handle, receipt)
            self._filesystem.fsync_file(handle)
        except BaseException as original:
            primary = original
        try:
            self._filesystem.close(handle)
        except BaseException as close_failure:
            if primary is None:
                primary = close_failure
            else:
                cleanup_failures.append(type(close_failure).__name__)

        if primary is not None:
            try:
                self._filesystem.fsync_directory(self._root)
            except BaseException as directory_failure:
                cleanup_failures.append(type(directory_failure).__name__)
            failure = AuthorityConsumptionError(
                "POST_CREATE", True, primary, tuple(cleanup_failures)
            )
            raise failure from primary

        try:
            self._filesystem.fsync_directory(self._root)
        except BaseException as original:
            raise AuthorityConsumptionError(
                "POST_CREATE_DURABILITY", True, original
            ) from original
        return True


class AtomicPublisher:
    """Publishes canonical bytes with exclusive staging and no replacement."""

    def __init__(self, filesystem: DurableFileSyscalls, output_root: str, binding: RunBinding):
        if output_root != OUTPUT_ROOT:
            raise PathPolicyError("output root differs from compiled root")
        binding.validate()
        self._filesystem = filesystem
        self._root = output_root
        self._binding = binding
        self._run_id = binding.run_id

    def publish(self, kind: str, value: dict[str, Any]) -> str:
        self._binding.validate()
        kind = _leaf(kind, "artifact kind")
        token = hashlib.sha256((self._run_id + ":" + kind).encode()).hexdigest()
        stage = _leaf(f".{token}.{kind}.stage", "staging path")
        destination = _leaf(f"{token}.{kind}.json", "destination path")
        return self._publish_exact(stage, destination, value)

    def publish_hash_evidence(self, value: dict[str, Any]) -> str:
        self._binding.validate()
        return self._publish_exact(HASH_EVIDENCE_STAGE_LEAF, HASH_EVIDENCE_LEAF, value)

    def publish_terminal_receipt(self, value: dict[str, Any]) -> str:
        self._binding.validate()
        return self._publish_exact(
            TERMINAL_RECEIPT_STAGE_LEAF, TERMINAL_RECEIPT_LEAF, value
        )

    def _publish_exact(
        self, stage: str, destination: str, value: dict[str, Any]
    ) -> str:
        stage = _leaf(stage, "staging path")
        destination = _leaf(destination, "destination path")
        raw = canonical_bytes(value)
        if len(raw) > MAX_RECEIPT_BYTES:
            raise ReadLimitError("publication exceeds limit")
        try:
            handle = self._filesystem.open_exclusive(self._root, stage)
        except FileExistsError as exc:
            raise PublicationError("staging file already exists") from exc
        except BaseException as exc:
            raise PublicationError("exclusive staging creation failed") from exc
        try:
            self._filesystem.write_all(handle, raw)
            self._filesystem.fsync_file(handle)
            self._filesystem.close(handle)
            handle = None
            self._filesystem.rename_no_replace(self._root, stage, destination)
            self._filesystem.fsync_directory(self._root)
            return destination
        except BaseException as exc:
            if handle is not None:
                try:
                    self._filesystem.close(handle)
                except BaseException:
                    pass
            try:
                self._filesystem.unlink(self._root, stage)
                self._filesystem.fsync_directory(self._root)
            except BaseException:
                pass
            if isinstance(exc, HarnessError):
                raise
            raise PublicationError("atomic publication failed") from exc


@dataclass(frozen=True)
class OpenExecutable:
    handle: object
    identity: FileIdentity
    sha256: str
    size: int


def hash_executable(
    operations: PosixLowLevelReadOperations,
    path: str,
    binding: RunBinding,
    *,
    chunk_bytes: int = 65536,
    max_bytes: int = MAX_EXECUTABLE_BYTES,
) -> OpenExecutable:
    """Hash one exact regular file and retain its verified descriptor."""
    binding.validate()
    if operations._binding != binding:
        raise RunAuthorityInvalid("reader binding differs")
    if path != RUNTIME_EXECUTABLE_PATH:
        raise PathPolicyError("runtime executable path differs from compiled config")
    if type(chunk_bytes) is not int or chunk_bytes <= 0 or type(max_bytes) is not int or max_bytes <= 0:
        raise ReadLimitError("hash limits are invalid")
    before = operations.lstat(path)
    if not stat.S_ISREG(before.mode):
        raise FileTypeError(path)
    if before.size < 0 or before.size > max_bytes:
        raise ReadLimitError("runtime executable exceeds limit")
    handle = operations.open_no_follow(path)
    try:
        opened = operations.fstat(handle)
        if opened != before or not stat.S_ISREG(opened.mode):
            raise FileIdentityError(path)
        digest = hashlib.sha256()
        count = 0
        while count < opened.size:
            raw = operations.read(handle, min(chunk_bytes, opened.size - count))
            if not raw:
                break
            count += len(raw)
            if count > max_bytes:
                raise ReadLimitError("runtime executable exceeds limit")
            digest.update(raw)
        after_fd = operations.fstat(handle)
        after_path = operations.lstat(path)
        if count != opened.size or after_fd != opened or after_path != opened:
            raise FileIdentityError(path)
        return OpenExecutable(handle, opened, digest.hexdigest(), count)
    except BaseException:
        operations.close(handle)
        raise


def hash_only_evidence(
    operations: PosixLowLevelReadOperations,
    path: str,
    binding: RunBinding,
) -> tuple[dict[str, Any], OpenExecutable]:
    binding.validate()
    opened = hash_executable(operations, path, binding)
    return ({
        "artifact": "fund_authenticated_wheel_inventory_runtime_hash_preflight_v4",
        "executable_path": path,
        "executable_sha256": opened.sha256,
        "executable_size": opened.size,
        "run_id": binding.run_id,
        "schema_version": SCHEMA_VERSION,
        "status": "HASHED_NOT_EXECUTED",
    }, opened)


def _hash_only_terminal_receipt(
    binding: RunBinding,
    status: str,
    evidence_sha256: str | None,
    error: BaseException | None,
) -> dict[str, Any]:
    binding.validate()
    if status not in {"COMPLETE", "FAILED"}:
        raise HarnessError("hash-only terminal status differs")
    if (status == "COMPLETE") != (evidence_sha256 is not None):
        raise HarnessError("terminal evidence binding differs")
    if evidence_sha256 is not None:
        _sha256(evidence_sha256, "evidence hash")
    if error is None:
        error_value = None
    elif isinstance(error, HarnessError):
        error_value = {"code": error.code, "detail": error.detail}
    else:
        error_value = {
            "code": "UNEXPECTED_TYPED_FAILURE",
            "detail": type(error).__name__,
        }
    return {
        "artifact": "fund_authenticated_wheel_inventory_prerun_v4_hash_only_terminal_receipt",
        "compiled_bindings": {
            "construction_acceptance_sha256": TRUSTED_CONSTRUCTION_ACCEPTANCE_SHA256,
            "mode": TRUSTED_MODE,
            "nonce": TRUSTED_NONCE,
            "run_id": TRUSTED_RUN_ID,
            "v3_config_sha256": TRUSTED_CONFIG_SHA256,
        },
        "error": error_value,
        "evidence_leaf": HASH_EVIDENCE_LEAF if evidence_sha256 is not None else None,
        "evidence_sha256": evidence_sha256,
        "forbidden_actions_observed": [],
        "schema_version": SCHEMA_VERSION,
        "status": status,
    }


def _record_terminal_publication_failure(
    original: BaseException, publication_failure: BaseException
) -> None:
    record = {
        "code": (
            publication_failure.code
            if isinstance(publication_failure, HarnessError)
            else "UNEXPECTED_TERMINAL_PUBLICATION_FAILURE"
        ),
        "type": type(publication_failure).__name__,
    }
    try:
        setattr(original, "terminal_publication_failure", record)
    except BaseException:
        pass


def _attempt_failed_terminal_receipt(
    publisher: AtomicPublisher,
    binding: RunBinding,
    original: BaseException,
) -> None:
    try:
        failed = _hash_only_terminal_receipt(binding, "FAILED", None, original)
        publisher.publish_terminal_receipt(failed)
    except BaseException as publication_failure:
        _record_terminal_publication_failure(original, publication_failure)


def execute_dormant_hash_only_once(
    binding: RunBinding,
    read_syscalls: PosixReadSyscalls,
    durable_syscalls: DurableFileSyscalls,
) -> tuple[bytes, bytes]:
    """Review-only orchestration using exclusively caller-injected capabilities."""
    binding.validate()
    authority = DurableOneShotAuthority(durable_syscalls, OUTPUT_ROOT, binding)
    publisher = AtomicPublisher(durable_syscalls, OUTPUT_ROOT, binding)
    try:
        consumed = authority.consume(binding.run_id, binding.nonce)
        if type(consumed) is not bool:
            raise RunAuthorityInvalid("authority result must be an exact bool")
        if not consumed:
            raise RunAuthorityExhausted("compiled hash-only authority is exhausted")
    except RunAuthorityExhausted:
        raise
    except AuthorityConsumptionError as original:
        if original.possibly_consumed:
            _attempt_failed_terminal_receipt(publisher, binding, original)
        raise
    except BaseException as original:
        _attempt_failed_terminal_receipt(publisher, binding, original)
        raise

    evidence: dict[str, Any] | None = None
    try:
        operations = PosixLowLevelReadOperations(read_syscalls, binding)
        opened: OpenExecutable | None = None
        try:
            evidence, opened = hash_only_evidence(
                operations, RUNTIME_EXECUTABLE_PATH, binding
            )
        finally:
            if opened is not None:
                operations.close(opened.handle)

        evidence_bytes = canonical_bytes(evidence)
        evidence_sha256 = hashlib.sha256(evidence_bytes).hexdigest()
        publisher.publish_hash_evidence(evidence)
        receipt = _hash_only_terminal_receipt(
            binding, "COMPLETE", evidence_sha256, None
        )
        receipt_bytes = canonical_bytes(receipt)
        publisher.publish_terminal_receipt(receipt)
        return evidence_bytes, receipt_bytes
    except BaseException as original:
        _attempt_failed_terminal_receipt(publisher, binding, original)
        raise


def execute_compiled_hash_only_once() -> tuple[bytes, bytes]:
    """Fail closed; activation requires a successor binding exact run acceptance."""
    raise RunAuthorityAbsent(
        "successor implementation with exact owner run acceptance is required"
    )


@dataclass(frozen=True)
class ProcessRequest:
    executable_descriptor: object
    executable_descriptor_path: str
    argv: tuple[str, ...]
    environment: tuple[tuple[str, str], ...]
    close_inherited_descriptors: bool
    deadline_ms: int
    max_output_bytes: int


class ProcessFacade(Protocol):
    def execute(self, request: ProcessRequest) -> bytes: ...


class VerifiedDescriptorRuntimeExecutor:
    """Dormant executor requiring the still-open verified descriptor."""

    def __init__(self, process: ProcessFacade):
        self._process = process

    def execute_verified(self, request: VerifiedExecutionRequest) -> bytes:
        if type(request) is not VerifiedExecutionRequest:
            raise RuntimeExecutionError("verified request type differs")
        handle = request.executable.handle
        if type(handle) is not int or handle < 0:
            raise RuntimeExecutionError("verified descriptor is invalid")
        if request.argv != RUNTIME_FIXED_ARGV or request.environment != ():
            raise RuntimeExecutionError("runtime invocation differs")
        if request.inherit_environment or not request.close_inherited_descriptors:
            raise RuntimeExecutionError("runtime isolation differs")
        if type(request.deadline_ms) is not int or request.deadline_ms <= 0:
            raise RuntimeExecutionError("deadline differs")
        if type(request.max_output_bytes) is not int or request.max_output_bytes <= 0:
            raise RuntimeExecutionError("output limit differs")
        process_request = ProcessRequest(
            executable_descriptor=handle,
            executable_descriptor_path=f"/dev/fd/{handle}",
            argv=request.argv,
            environment=(),
            close_inherited_descriptors=True,
            deadline_ms=request.deadline_ms,
            max_output_bytes=request.max_output_bytes,
        )
        output = self._process.execute(process_request)
        if type(output) is not bytes or len(output) > request.max_output_bytes:
            raise RuntimeExecutionError("runtime output violates bound")
        return output


def terminal_receipt(run_id: str, status: str, error: HarnessError | None = None) -> dict[str, Any]:
    if status not in {"COMPLETE", "BLOCKED", "FAILED"}:
        raise HarnessError("terminal status differs")
    return {
        "artifact": "fund_authenticated_wheel_inventory_prerun_v4_terminal_receipt",
        "error": None if error is None else {"code": error.code, "detail": error.detail},
        "forbidden_actions_observed": [],
        "run_id": _ascii(run_id, "run id"),
        "schema_version": SCHEMA_VERSION,
        "status": status,
    }


def compiled_launcher_paths() -> dict[str, str]:
    """Return constants only; this function performs no I/O."""
    return {
        "acceptance_path": ACCEPTANCE_PATH,
        "acceptance_sha256": ACCEPTANCE_SHA256,
        "config_path": CONFIG_PATH,
        "config_sha256": CONFIG_SHA256,
        "mode": TRUSTED_MODE,
        "nonce": TRUSTED_NONCE,
        "output_root": OUTPUT_ROOT,
        "run_id": TRUSTED_RUN_ID,
    }


def main() -> int:
    """Fail closed until a separately accepted exact run artifact is compiled in."""
    raise RunAuthorityAbsent("separate exact run acceptance is not compiled into v4")


__all__ = [
    "ACCEPTANCE_PATH", "ACCEPTANCE_SHA256", "AtomicPublisher",
    "AuthorityConsumptionError", "CONFIG_PATH",
    "CONFIG_SHA256", "DurableOneShotAuthority", "FileIdentityError", "FileTypeError",
    "HASH_EVIDENCE_LEAF", "HarnessError", "MAX_EXECUTABLE_BYTES", "OUTPUT_ROOT",
    "OpenExecutable",
    "OsDurableFileSyscalls", "OsReadSyscalls", "PathPolicyError",
    "PosixLowLevelReadOperations", "ProcessRequest", "RUNTIME_EXECUTABLE_PATH",
    "PublicationError", "ReadLimitError", "RunAuthorityAbsent", "RunAuthorityExhausted",
    "RunAuthorityInvalid", "RunBinding", "RuntimeExecutionError",
    "TRUSTED_CONFIG_SHA256", "TRUSTED_CONSTRUCTION_ACCEPTANCE_SHA256", "TRUSTED_MODE",
    "TERMINAL_RECEIPT_LEAF", "TRUSTED_NONCE", "TRUSTED_RUN_ID",
    "VerifiedDescriptorRuntimeExecutor", "compiled_launcher_paths", "hash_executable",
    "execute_dormant_hash_only_once", "hash_only_evidence", "main", "terminal_receipt",
]


if __name__ == "__main__":
    main()
