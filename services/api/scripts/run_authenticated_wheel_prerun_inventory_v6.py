"""Fresh one-shot hash-only harness with anchored output-root provisioning."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
import stat
from typing import Any, Protocol


WORKSPACE_ROOT = "${PROJECT_ROOT}"
OUTPUT_PARENT = "docs/fund/private"
OUTPUT_ROOT = "docs/fund/private/authenticated-wheel-prerun-v6"
RUNTIME_EXECUTABLE_PATH = "/opt/homebrew/bin/python3.13"
TRUSTED_RUN_ID = "pilot-project_owner-wheel-prerun-v6-hash-only-001"
TRUSTED_NONCE = "3aadf5d832fa01334a10e9a3db0dd18a1f6248f810e5caa0a2b6f1bb04f298c3"
TRUSTED_MODE = "hash_only"
MAX_EXECUTABLE_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_BYTES = 65536
SCHEMA_VERSION = "6.0"
HASH_EVIDENCE_LEAF = "runtime-hash-preflight.json"
TERMINAL_RECEIPT_LEAF = "terminal-receipt.json"


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


class HarnessV6Error(Exception):
    code = "HARNESS_V6_ERROR"

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}")


class BindingError(HarnessV6Error):
    code = "BINDING_INVALID"


class ProvisioningError(HarnessV6Error):
    code = "OUTPUT_ROOT_INVALID"


class AuthorityExhausted(HarnessV6Error):
    code = "AUTHORITY_EXHAUSTED"


class AuthorityCreationError(HarnessV6Error):
    code = "AUTHORITY_CREATION_FAILED"

    def __init__(self, possibly_consumed: bool, original: BaseException):
        self.possibly_consumed = possibly_consumed
        self.original = original
        super().__init__(
            f"possibly_consumed={str(possibly_consumed).lower()};"
            f"original={type(original).__name__}"
        )


class ReadError(HarnessV6Error):
    code = "EXECUTABLE_READ_FAILED"


class PublicationError(HarnessV6Error):
    code = "PUBLICATION_FAILED"


@dataclass(frozen=True)
class RunBinding:
    run_id: str = TRUSTED_RUN_ID
    nonce: str = TRUSTED_NONCE
    mode: str = TRUSTED_MODE

    def validate(self) -> None:
        if (self.run_id, self.nonce, self.mode) != (
            TRUSTED_RUN_ID,
            TRUSTED_NONCE,
            TRUSTED_MODE,
        ):
            raise BindingError("compiled v6 run identity differs")


@dataclass
class OwnedOutputRoot:
    descriptor: int
    created_parent: bool
    created_root: bool


class ProvisioningFacade(Protocol):
    def provision(self) -> OwnedOutputRoot: ...


class OsAnchoredProvisioner:
    """Open an absolute anchor, then walk/create only fixed path components."""

    @staticmethod
    def _validate_directory(descriptor: int, label: str) -> None:
        details = os.fstat(descriptor)
        if (
            not stat.S_ISDIR(details.st_mode)
            or details.st_uid != os.geteuid()
            or details.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        ):
            raise ProvisioningError(f"{label} is not exclusively owner-controlled")

    @staticmethod
    def _open_child(parent: int, leaf: str) -> int:
        return os.open(
            leaf,
            os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY,
            dir_fd=parent,
        )

    def provision(self) -> OwnedOutputRoot:
        descriptors: list[int] = []
        created_parent = False
        created_root = False
        try:
            current = os.open(
                WORKSPACE_ROOT,
                os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY,
            )
            descriptors.append(current)
            self._validate_directory(current, "workspace root")
            for leaf in ("docs", "fund"):
                current = self._open_child(current, leaf)
                descriptors.append(current)
                self._validate_directory(current, leaf)
            for leaf, is_parent in (("private", True), ("authenticated-wheel-prerun-v6", False)):
                try:
                    next_descriptor = self._open_child(current, leaf)
                except FileNotFoundError:
                    os.mkdir(leaf, 0o700, dir_fd=current)
                    os.fsync(current)
                    if is_parent:
                        created_parent = True
                    else:
                        created_root = True
                    next_descriptor = self._open_child(current, leaf)
                current = next_descriptor
                descriptors.append(current)
                self._validate_directory(current, leaf)
            owned = descriptors.pop()
            return OwnedOutputRoot(owned, created_parent, created_root)
        except HarnessV6Error:
            raise
        except BaseException as exc:
            raise ProvisioningError(type(exc).__name__) from exc
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)


class ReadFacade(Protocol):
    def hash_exact_executable(self) -> tuple[str, int]: ...


class OsExactExecutableReader:
    def hash_exact_executable(self) -> tuple[str, int]:
        before = os.lstat(RUNTIME_EXECUTABLE_PATH)
        if not stat.S_ISREG(before.st_mode) or not 0 <= before.st_size <= MAX_EXECUTABLE_BYTES:
            raise ReadError("target is not a bounded regular file")
        descriptor = os.open(
            RUNTIME_EXECUTABLE_PATH,
            os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW,
        )
        try:
            opened = os.fstat(descriptor)
            identity = lambda value: (
                value.st_mode,
                value.st_size,
                value.st_dev,
                value.st_ino,
                value.st_mtime_ns,
                value.st_ctime_ns,
            )
            if identity(opened) != identity(before) or not stat.S_ISREG(opened.st_mode):
                raise ReadError("target identity changed before read")
            digest = hashlib.sha256()
            count = 0
            while count < opened.st_size:
                raw = os.read(descriptor, min(65536, opened.st_size - count))
                if not raw:
                    break
                digest.update(raw)
                count += len(raw)
            if (
                count != opened.st_size
                or identity(os.fstat(descriptor)) != identity(opened)
                or identity(os.lstat(RUNTIME_EXECUTABLE_PATH)) != identity(opened)
            ):
                raise ReadError("target identity changed while reading")
            return digest.hexdigest(), count
        except HarnessV6Error:
            raise
        except BaseException as exc:
            raise ReadError(type(exc).__name__) from exc
        finally:
            os.close(descriptor)


class DurableFacade(Protocol):
    def create_once(self, leaf: str, raw: bytes) -> bool: ...
    def publish(self, stage: str, destination: str, raw: bytes) -> None: ...


class OsOwnedRootDurableFacade:
    def __init__(self, owned_root: OwnedOutputRoot):
        self._root = owned_root

    @staticmethod
    def _leaf(value: str) -> str:
        if not value or value in {".", ".."} or "/" in value or "\\" in value:
            raise PublicationError("invalid output leaf")
        return value

    def _write_new(self, leaf: str, raw: bytes) -> int:
        if len(raw) > MAX_ARTIFACT_BYTES:
            raise PublicationError("artifact exceeds limit")
        descriptor = os.open(
            self._leaf(leaf),
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
            0o600,
            dir_fd=self._root.descriptor,
        )
        offset = 0
        try:
            while offset < len(raw):
                written = os.write(descriptor, raw[offset:])
                if written <= 0:
                    raise PublicationError("short durable write")
                offset += written
            os.fsync(descriptor)
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def create_once(self, leaf: str, raw: bytes) -> bool:
        try:
            descriptor = os.open(
                self._leaf(leaf),
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
                0o600,
                dir_fd=self._root.descriptor,
            )
        except FileExistsError:
            return False
        except BaseException as original:
            raise AuthorityCreationError(False, original) from original
        primary: BaseException | None = None
        try:
            if len(raw) > MAX_ARTIFACT_BYTES:
                raise PublicationError("authority artifact exceeds limit")
            offset = 0
            while offset < len(raw):
                written = os.write(descriptor, raw[offset:])
                if written <= 0:
                    raise PublicationError("short authority write")
                offset += written
            os.fsync(descriptor)
        except BaseException as original:
            primary = original
        try:
            os.close(descriptor)
        except BaseException as original:
            if primary is None:
                primary = original
        try:
            os.fsync(self._root.descriptor)
        except BaseException as original:
            if primary is None:
                primary = original
        if primary is not None:
            raise AuthorityCreationError(True, primary) from primary
        return True

    def publish(self, stage: str, destination: str, raw: bytes) -> None:
        stage = self._leaf(stage)
        destination = self._leaf(destination)
        descriptor: int | None = None
        try:
            descriptor = self._write_new(stage, raw)
            os.close(descriptor)
            descriptor = None
            os.link(
                stage,
                destination,
                src_dir_fd=self._root.descriptor,
                dst_dir_fd=self._root.descriptor,
                follow_symlinks=False,
            )
            os.unlink(stage, dir_fd=self._root.descriptor)
            os.fsync(self._root.descriptor)
        except BaseException as exc:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except BaseException:
                    pass
            try:
                os.unlink(stage, dir_fd=self._root.descriptor)
            except BaseException:
                pass
            if isinstance(exc, HarnessV6Error):
                raise
            raise PublicationError(type(exc).__name__) from exc


def _authority_bytes(binding: RunBinding) -> bytes:
    return canonical_bytes({
        "artifact": "fund_authenticated_wheel_inventory_prerun_v6_authority_receipt",
        "mode": binding.mode,
        "nonce_sha256": hashlib.sha256(binding.nonce.encode()).hexdigest(),
        "run_id": binding.run_id,
        "schema_version": SCHEMA_VERSION,
        "status": "CONSUMED",
    })


def authority_leaf(binding: RunBinding) -> str:
    return f"authority-{hashlib.sha256(binding.run_id.encode()).hexdigest()}.json"


def execute_hash_only_once(
    binding: RunBinding,
    reader: ReadFacade,
    durable: DurableFacade,
) -> tuple[bytes, bytes]:
    binding.validate()
    try:
        if not durable.create_once(authority_leaf(binding), _authority_bytes(binding)):
            raise AuthorityExhausted("v6 authority already consumed")
    except AuthorityExhausted:
        raise
    except AuthorityCreationError as original:
        if original.possibly_consumed:
            _attempt_failed_receipt(binding, durable, original)
        raise
    except BaseException as original:
        _attempt_failed_receipt(binding, durable, original)
        raise
    try:
        executable_sha256, executable_size = reader.hash_exact_executable()
        evidence = {
            "artifact": "fund_authenticated_wheel_inventory_runtime_hash_preflight_v6",
            "executable_path": RUNTIME_EXECUTABLE_PATH,
            "executable_sha256": executable_sha256,
            "executable_size": executable_size,
            "run_id": binding.run_id,
            "schema_version": SCHEMA_VERSION,
            "status": "HASHED_NOT_EXECUTED",
        }
        evidence_raw = canonical_bytes(evidence)
        durable.publish(".runtime-hash-preflight.json.stage", HASH_EVIDENCE_LEAF, evidence_raw)
        receipt = {
            "artifact": "fund_authenticated_wheel_inventory_prerun_v6_terminal_receipt",
            "error": None,
            "evidence_sha256": hashlib.sha256(evidence_raw).hexdigest(),
            "forbidden_actions_observed": [],
            "run_id": binding.run_id,
            "schema_version": SCHEMA_VERSION,
            "status": "COMPLETE",
        }
        receipt_raw = canonical_bytes(receipt)
        durable.publish(".terminal-receipt.json.stage", TERMINAL_RECEIPT_LEAF, receipt_raw)
        return evidence_raw, receipt_raw
    except BaseException as original:
        _attempt_failed_receipt(binding, durable, original)
        raise


def _attempt_failed_receipt(
    binding: RunBinding,
    durable: DurableFacade,
    original: BaseException,
) -> None:
    error = {
        "code": original.code if isinstance(original, HarnessV6Error) else "UNEXPECTED_TYPED_FAILURE",
        "detail": original.detail if isinstance(original, HarnessV6Error) else type(original).__name__,
    }
    failed = canonical_bytes({
        "artifact": "fund_authenticated_wheel_inventory_prerun_v6_terminal_receipt",
        "error": error,
        "evidence_sha256": None,
        "forbidden_actions_observed": [],
        "run_id": binding.run_id,
        "schema_version": SCHEMA_VERSION,
        "status": "FAILED",
    })
    try:
        durable.publish(".terminal-receipt.json.stage", TERMINAL_RECEIPT_LEAF, failed)
    except BaseException:
        pass


__all__ = [
    "AuthorityExhausted",
    "AuthorityCreationError",
    "BindingError",
    "HASH_EVIDENCE_LEAF",
    "OsAnchoredProvisioner",
    "OsExactExecutableReader",
    "OsOwnedRootDurableFacade",
    "OUTPUT_ROOT",
    "ProvisioningError",
    "RUNTIME_EXECUTABLE_PATH",
    "RunBinding",
    "TERMINAL_RECEIPT_LEAF",
    "TRUSTED_NONCE",
    "TRUSTED_RUN_ID",
    "authority_leaf",
    "execute_hash_only_once",
]
