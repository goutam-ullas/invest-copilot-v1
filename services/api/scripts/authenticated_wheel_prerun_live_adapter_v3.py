"""Bounded live adapter for the governed wheel pre-run inventory.

This module is deliberately inert.  It accepts canonical configuration bytes and
injected low-level capabilities; importing it or constructing its objects performs
no I/O.  A future, separately authorized launcher may supply real capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
import hashlib
import json
import re
import stat
from typing import Any, Protocol, Sequence

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import (
    ContractError,
    canonical_bytes,
    canonical_object,
    normalize_project_name,
)
from packaging.version import InvalidVersion, Version
from scripts.inventory_authenticated_wheel_prerun_evidence_v2 import (
    InventoryConfig,
    TargetRuntime,
)


SCHEMA_VERSION = "3.0"
RUNTIME_REPORT_SCRIPT = (
    "import json,platform,sys;"
    "print(json.dumps({'implementation':platform.python_implementation(),"
    "'platform_machine':platform.machine(),'platform_system':platform.system(),"
    "'python_version':platform.python_version()},sort_keys=True,separators=(',',':')))"
)
RUNTIME_FIXED_ARGV = ("verified-python", "-I", "-S", "-B", "-c", RUNTIME_REPORT_SCRIPT)
_PATH_META = frozenset("*?[]{}~")
_NAME = re.compile(r"^[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*$")
_VERSION = re.compile(r"^[A-Za-z0-9]+(?:[._+!-][A-Za-z0-9]+)*$")
_TOP_LEVEL_FIELDS = {
    "schema_version",
    "owner_identity",
    "owner_profile_id",
    "run_id",
    "target_runtime",
    "direct_roots",
    "read_roots",
    "paths",
    "limits",
    "runtime",
}
_PATH_FIELDS = {
    "project",
    "installed_metadata",
    "cache_wheels",
    "existing_artifacts",
}
_TARGET_FIELDS = {
    "implementation",
    "python_version",
    "platform_system",
    "platform_machine",
}
_LIMIT_FIELDS = {"per_file_bytes", "aggregate_bytes", "read_chunk_bytes"}
_RUNTIME_FIELDS = {
    "evidence_path",
    "executable_path",
    "executable_sha256",
    "authority_enabled",
    "authority_run_id",
    "authority_nonce",
    "deadline_ms",
    "max_output_bytes",
}


class AdapterError(Exception):
    """Base class for deterministic adapter failures."""

    code = "ADAPTER_ERROR"

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}")


class ConfigError(AdapterError):
    code = "CONFIG_INVALID"


class PathPolicyError(AdapterError):
    code = "PATH_POLICY_VIOLATION"


class FileTypeError(AdapterError):
    code = "FILE_TYPE_INVALID"


class FileRaceError(AdapterError):
    code = "FILE_IDENTITY_CHANGED"


class LimitError(AdapterError):
    code = "READ_LIMIT_EXCEEDED"


class MetadataError(AdapterError):
    code = "METADATA_INVALID"


class RuntimeAuthorityError(AdapterError):
    code = "RUNTIME_AUTHORITY_INVALID"


class RuntimeEvidenceError(AdapterError):
    code = "RUNTIME_EVIDENCE_INVALID"


@dataclass(frozen=True)
class FileIdentity:
    mode: int
    size: int
    device: int
    inode: int
    mtime_ns: int = 0
    ctime_ns: int = 0


class LowLevelReadOperations(Protocol):
    """Minimum no-follow file capability supplied by a future launcher."""

    def lstat(self, path: str) -> FileIdentity: ...
    def open_no_follow(self, path: str) -> object: ...
    def fstat(self, handle: object) -> FileIdentity: ...
    def read(self, handle: object, size: int) -> bytes: ...
    def close(self, handle: object) -> None: ...


@dataclass(frozen=True)
class VerifiedExecutable:
    """An open executable capability whose bytes and identity were verified."""

    handle: object
    identity_before_open: FileIdentity
    identity_after_open: FileIdentity
    identity_after_hash: FileIdentity
    sha256: str


@dataclass(frozen=True)
class VerifiedExecutionRequest:
    executable: VerifiedExecutable
    argv: tuple[str, ...]
    environment: tuple[tuple[str, str], ...]
    inherit_environment: bool
    close_inherited_descriptors: bool
    deadline_ms: int
    max_output_bytes: int


class RuntimeExecutor(Protocol):
    def execute_verified(self, request: VerifiedExecutionRequest) -> bytes: ...


class AtomicOneShotAuthority(Protocol):
    """Externally shared atomic authority; True means this call consumed it."""

    def consume(self, run_id: str, nonce: str) -> bool: ...


@dataclass(frozen=True)
class RuntimeConfig:
    evidence_path: str
    executable_path: str
    executable_sha256: str
    authority_enabled: bool
    authority_run_id: str
    authority_nonce: str
    deadline_ms: int
    max_output_bytes: int


@dataclass(frozen=True)
class _OpenVerifiedFile:
    handle: object
    raw: bytes
    identity_before_open: FileIdentity
    identity_after_open: FileIdentity
    identity_after_read: FileIdentity


@dataclass(frozen=True)
class AdapterConfig:
    owner_identity: str
    owner_profile_id: str
    run_id: str
    target_runtime: TargetRuntime
    direct_roots: tuple[str, ...]
    read_roots: tuple[str, ...]
    project_paths: tuple[str, ...]
    installed_metadata_paths: tuple[str, ...]
    cache_wheel_paths: tuple[str, ...]
    existing_artifact_paths: tuple[str, ...]
    per_file_bytes: int
    aggregate_bytes: int
    read_chunk_bytes: int
    runtime: RuntimeConfig

    @property
    def target_runtime_candidate_paths(self) -> tuple[str, ...]:
        return (self.runtime.evidence_path,)

    def to_inventory_config(self) -> InventoryConfig:
        return InventoryConfig(
            owner_identity=self.owner_identity,
            owner_profile_id=self.owner_profile_id,
            run_id=self.run_id,
            target_runtime=self.target_runtime,
            direct_roots=self.direct_roots,
            read_roots=self.read_roots,
            project_paths=self.project_paths,
            target_runtime_candidate_paths=self.target_runtime_candidate_paths,
            installed_metadata_paths=self.installed_metadata_paths,
            cache_wheel_paths=self.cache_wheel_paths,
            existing_artifact_paths=self.existing_artifact_paths,
            authority_present=False,
            authority_exhausted=False,
        )


def _exact_mapping(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != fields:
        raise ConfigError(f"{label} fields differ")
    return value


def _text(value: Any, label: str) -> str:
    if type(value) is not str or not value or not value.isascii():
        raise ConfigError(f"{label} must be non-empty ASCII")
    return value


def _boolean(value: Any, label: str) -> bool:
    if type(value) is not bool:
        raise ConfigError(f"{label} must be an exact bool")
    return value


def _positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value <= 0:
        raise ConfigError(f"{label} must be a positive exact integer")
    return value


def _sha256(value: Any, label: str) -> str:
    value = _text(value, label)
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ConfigError(f"{label} must be a lowercase SHA-256")
    return value


def _path(value: Any, label: str) -> str:
    value = _text(value, label)
    if "\\" in value or any(character in value for character in _PATH_META):
        raise ConfigError(f"{label} must be an exact path without expansion")
    parts = value[1:].split("/") if value.startswith("/") else value.split("/")
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ConfigError(f"{label} must be normalized")
    return value


def _path_array(value: Any, label: str) -> tuple[str, ...]:
    if type(value) is not list:
        raise ConfigError(f"{label} must be an explicit array")
    paths = tuple(_path(item, label) for item in value)
    if paths != tuple(sorted(paths)) or len(paths) != len(set(paths)):
        raise ConfigError(f"{label} must be unique and canonically ordered")
    return paths


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _validate_path_topology(roots: tuple[str, ...], groups: Sequence[tuple[str, ...]]) -> None:
    for index, root in enumerate(roots):
        if any(_under(root, other) for other in roots[:index]):
            raise ConfigError("read roots must not overlap")
    flattened = [path for group in groups for path in group]
    if len(flattened) != len(set(flattened)):
        raise ConfigError("candidate paths must not overlap between categories")
    for index, path in enumerate(sorted(flattened)):
        if not any(_under(path, root) for root in roots):
            raise ConfigError("candidate path falls outside read roots")
        if index and _under(path, sorted(flattened)[index - 1]):
            raise ConfigError("candidate paths must not contain one another")


def _direct_roots(value: Any) -> tuple[str, ...]:
    if type(value) is not list:
        raise ConfigError("direct_roots must be an explicit array")
    roots: list[str] = []
    normalized_names: set[str] = set()
    for item in value:
        item = _text(item, "direct root")
        if item.count("==") != 1:
            raise ConfigError("direct roots must be exact name==version pins")
        name, raw_version = item.split("==")
        if (
            not name
            or not raw_version
            or any(character.isspace() for character in item)
        ):
            raise ConfigError("direct root pin contains an empty or whitespace component")
        try:
            normalized_name = normalize_project_name(name)
        except ContractError as exc:
            raise ConfigError("direct root name is invalid") from exc
        if name != normalized_name:
            raise ConfigError("direct root name is not canonical")
        try:
            parsed_version = Version(raw_version)
        except InvalidVersion as exc:
            raise ConfigError("direct root version is invalid") from exc
        if str(parsed_version) != raw_version:
            raise ConfigError("direct root version is not canonical")
        if normalized_name in normalized_names:
            raise ConfigError("direct roots duplicate a normalized project name")
        normalized_names.add(normalized_name)
        roots.append(f"{normalized_name}=={raw_version}")
    result = tuple(roots)
    if result != tuple(sorted(result)) or len(result) != len(set(result)):
        raise ConfigError("direct_roots must be unique and canonically ordered")
    return result


def parse_config(raw: bytes) -> AdapterConfig:
    """Parse exact canonical JSON bytes without consulting external state."""
    if type(raw) is not bytes:
        raise ConfigError("config must be bytes")
    try:
        value = canonical_object(raw)
    except Exception as exc:
        raise ConfigError("config is not canonical JSON") from exc
    if canonical_bytes(value) != raw:
        raise ConfigError("config bytes are not canonical")
    value = _exact_mapping(value, _TOP_LEVEL_FIELDS, "config")
    if value["schema_version"] != SCHEMA_VERSION:
        raise ConfigError("schema_version differs")
    target_value = _exact_mapping(value["target_runtime"], _TARGET_FIELDS, "target runtime")
    target = TargetRuntime(**{
        key: _text(target_value[key], f"target runtime {key}") for key in sorted(_TARGET_FIELDS)
    })
    direct_roots = _direct_roots(value["direct_roots"])
    roots = _path_array(value["read_roots"], "read roots")
    paths = _exact_mapping(value["paths"], _PATH_FIELDS, "paths")
    project = _path_array(paths["project"], "project paths")
    metadata = _path_array(paths["installed_metadata"], "metadata paths")
    wheels = _path_array(paths["cache_wheels"], "cache wheel paths")
    artifacts = _path_array(paths["existing_artifacts"], "artifact paths")
    limits = _exact_mapping(value["limits"], _LIMIT_FIELDS, "limits")
    per_file = _positive_int(limits["per_file_bytes"], "per-file limit")
    aggregate = _positive_int(limits["aggregate_bytes"], "aggregate limit")
    chunk = _positive_int(limits["read_chunk_bytes"], "read chunk limit")
    if chunk > per_file or per_file > aggregate:
        raise ConfigError("limits must satisfy chunk <= per-file <= aggregate")
    runtime_value = _exact_mapping(value["runtime"], _RUNTIME_FIELDS, "runtime")
    runtime = RuntimeConfig(
        evidence_path=_path(runtime_value["evidence_path"], "runtime evidence path"),
        executable_path=_path(runtime_value["executable_path"], "runtime executable path"),
        executable_sha256=_sha256(runtime_value["executable_sha256"], "runtime executable hash"),
        authority_enabled=_boolean(runtime_value["authority_enabled"], "runtime authority_enabled"),
        authority_run_id=_text(runtime_value["authority_run_id"], "runtime authority run id"),
        authority_nonce=_text(runtime_value["authority_nonce"], "runtime authority nonce"),
        deadline_ms=_positive_int(runtime_value["deadline_ms"], "runtime deadline"),
        max_output_bytes=_positive_int(
            runtime_value["max_output_bytes"], "runtime output limit"
        ),
    )
    if runtime.authority_run_id != value["run_id"]:
        raise ConfigError("runtime authority run id differs from config run id")
    if runtime.max_output_bytes > per_file:
        raise ConfigError("runtime output limit exceeds per-file limit")
    _validate_path_topology(
        roots,
        (project, metadata, wheels, artifacts, (runtime.evidence_path,), (runtime.executable_path,)),
    )
    return AdapterConfig(
        owner_identity=_text(value["owner_identity"], "owner identity"),
        owner_profile_id=_text(value["owner_profile_id"], "owner profile id"),
        run_id=_text(value["run_id"], "run id"),
        target_runtime=target,
        direct_roots=direct_roots,
        read_roots=roots,
        project_paths=project,
        installed_metadata_paths=metadata,
        cache_wheel_paths=wheels,
        existing_artifact_paths=artifacts,
        per_file_bytes=per_file,
        aggregate_bytes=aggregate,
        read_chunk_bytes=chunk,
        runtime=runtime,
    )


def _normalize_name(value: str) -> str:
    if not _NAME.fullmatch(value):
        raise MetadataError("Name header is invalid")
    return re.sub(r"[-_.]+", "-", value).lower()


def project_metadata(raw: bytes) -> bytes:
    """Project distribution METADATA bytes to canonical compact evidence."""
    if type(raw) is not bytes or b"\x00" in raw:
        raise MetadataError("METADATA must be NUL-free bytes")
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
    except Exception as exc:
        raise MetadataError("METADATA parsing failed") from exc
    if message.defects:
        raise MetadataError("METADATA contains parser defects")
    names = message.get_all("Name", [])
    versions = message.get_all("Version", [])
    if len(names) != 1 or len(versions) != 1:
        raise MetadataError("METADATA requires exactly one Name and Version")
    name = str(names[0])
    version = str(versions[0])
    if not name.isascii() or not version.isascii() or not _VERSION.fullmatch(version):
        raise MetadataError("METADATA name or version is invalid")
    return canonical_bytes({"name": _normalize_name(name), "version": version})


class AuthenticatedWheelPrerunAdapter:
    """ReadOnlyInventoryAdapter backed solely by injected capabilities."""

    def __init__(
        self,
        config: AdapterConfig,
        operations: LowLevelReadOperations,
        executor: RuntimeExecutor | None = None,
        runtime_authority: AtomicOneShotAuthority | None = None,
    ) -> None:
        self._config = config
        self._operations = operations
        self._executor = executor
        self._runtime_authority = runtime_authority
        self._aggregate_read = 0
        self._project = frozenset(config.project_paths)
        self._metadata = frozenset(config.installed_metadata_paths)
        self._wheels = frozenset(config.cache_wheel_paths)
        self._artifacts = frozenset(config.existing_artifact_paths)

    def _account(self, amount: int) -> None:
        if type(amount) is not int or amount < 0:
            raise AdapterError("accounting amount is invalid")
        updated = self._aggregate_read + amount
        if updated > self._config.aggregate_bytes:
            self._aggregate_read = self._config.aggregate_bytes
            raise LimitError("aggregate byte limit exceeded")
        self._aggregate_read = updated

    def _account_failure(self, amount: int | None = None) -> None:
        if type(amount) is not int or amount < 0:
            self._aggregate_read = self._config.aggregate_bytes
            return
        self._aggregate_read = min(
            self._config.aggregate_bytes, self._aggregate_read + amount
        )

    def _remaining(self) -> int:
        remaining = self._config.aggregate_bytes - self._aggregate_read
        if remaining < 0:
            raise AdapterError("aggregate accounting invariant violated")
        return remaining

    def _open_verified_file(self, path: str) -> _OpenVerifiedFile | None:
        try:
            before = self._operations.lstat(path)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise AdapterError(f"initial lstat failed: {path}") from exc
        if type(before) is not FileIdentity:
            raise AdapterError("low-level identity contract violated")
        if not stat.S_ISREG(before.mode):
            raise FileTypeError(path)
        if before.size < 0 or before.size > self._config.per_file_bytes:
            raise LimitError(f"per-file byte limit exceeded: {path}")
        read_limit = min(self._config.per_file_bytes, self._remaining())
        if before.size > read_limit:
            raise LimitError(f"aggregate byte limit insufficient for declared file: {path}")
        handle: object | None = None
        try:
            try:
                handle = self._operations.open_no_follow(path)
                opened = self._operations.fstat(handle)
            except OSError as exc:
                raise FileRaceError(path) from exc
            if type(opened) is not FileIdentity:
                raise AdapterError("low-level identity contract violated")
            if opened != before or not stat.S_ISREG(opened.mode):
                raise FileRaceError(path)
            chunks: list[bytes] = []
            count = 0
            while count < opened.size:
                remaining = self._remaining()
                if remaining <= 0:
                    raise LimitError(f"aggregate byte limit exhausted before read: {path}")
                requested = min(
                    self._config.read_chunk_bytes,
                    read_limit - count,
                    remaining,
                    opened.size - count,
                )
                if requested <= 0:
                    raise LimitError(f"per-file byte limit exceeded: {path}")
                try:
                    chunk = self._operations.read(handle, requested)
                except OSError as exc:
                    raise AdapterError(f"low-level read failed: {path}") from exc
                if type(chunk) is not bytes:
                    self._account_failure()
                    raise AdapterError("low-level read contract violated")
                if len(chunk) > requested:
                    self._account_failure(len(chunk))
                    raise AdapterError("low-level read contract violated")
                if not chunk:
                    break
                count += len(chunk)
                if count > self._config.per_file_bytes:
                    raise LimitError(f"per-file byte limit exceeded: {path}")
                self._account(len(chunk))
                chunks.append(chunk)
            try:
                after_fd = self._operations.fstat(handle)
                after_path = self._operations.lstat(path)
            except (FileNotFoundError, OSError) as exc:
                raise FileRaceError(path) from exc
            if type(after_fd) is not FileIdentity or type(after_path) is not FileIdentity:
                raise AdapterError("low-level identity contract violated")
            if after_fd != opened or after_path != opened or count != opened.size:
                raise FileRaceError(path)
            return _OpenVerifiedFile(handle, b"".join(chunks), before, opened, after_fd)
        except Exception:
            if handle is not None:
                self._operations.close(handle)
            raise

    def _bounded_read(self, path: str) -> bytes | None:
        opened = self._open_verified_file(path)
        if opened is None:
            return None
        try:
            return opened.raw
        finally:
            self._operations.close(opened.handle)

    def _runtime_evidence(self) -> bytes | None:
        runtime = self._config.runtime
        if type(runtime.authority_enabled) is not bool:
            raise RuntimeAuthorityError("authority_enabled must be an exact bool")
        if not runtime.authority_enabled:
            return None
        if self._executor is None:
            raise RuntimeAuthorityError("runtime executor is absent")
        if self._runtime_authority is None:
            raise RuntimeAuthorityError("external one-shot authority is absent")
        executable = self._open_verified_file(runtime.executable_path)
        if executable is None:
            raise RuntimeEvidenceError("configured executable is absent")
        try:
            digest = hashlib.sha256(executable.raw).hexdigest()
            if digest != runtime.executable_sha256:
                raise RuntimeEvidenceError("configured executable hash differs")
            verified = VerifiedExecutable(
                handle=executable.handle,
                identity_before_open=executable.identity_before_open,
                identity_after_open=executable.identity_after_open,
                identity_after_hash=executable.identity_after_read,
                sha256=digest,
            )
            remaining = self._remaining()
            output_limit = min(runtime.max_output_bytes, remaining)
            minimum_output = len(canonical_bytes({
                "implementation": self._config.target_runtime.implementation,
                "platform_machine": self._config.target_runtime.platform_machine,
                "platform_system": self._config.target_runtime.platform_system,
                "python_version": self._config.target_runtime.python_version,
            }))
            if output_limit < minimum_output:
                raise LimitError("aggregate byte limit insufficient for runtime report")
            request = VerifiedExecutionRequest(
                executable=verified,
                argv=RUNTIME_FIXED_ARGV,
                environment=(),
                inherit_environment=False,
                close_inherited_descriptors=True,
                deadline_ms=runtime.deadline_ms,
                max_output_bytes=output_limit,
            )
            consumed = self._runtime_authority.consume(
                runtime.authority_run_id, runtime.authority_nonce
            )
            if type(consumed) is not bool:
                raise RuntimeAuthorityError("authority consume result must be an exact bool")
            if not consumed:
                raise RuntimeAuthorityError("runtime execution authority is exhausted")
            try:
                output = self._executor.execute_verified(request)
            except BaseException:
                self._verify_runtime_identity(executable, runtime.executable_path)
                raise
            self._verify_runtime_identity(executable, runtime.executable_path)
            if type(output) is not bytes:
                self._account_failure()
                raise RuntimeEvidenceError("runtime report output is invalid")
            self._account(len(output))
            if len(output) > output_limit:
                raise RuntimeEvidenceError("runtime report output is invalid")
            try:
                report = canonical_object(output)
            except Exception as exc:
                raise RuntimeEvidenceError("runtime report is not canonical JSON") from exc
            if canonical_bytes(report) != output or type(report) is not dict or set(report) != _TARGET_FIELDS:
                raise RuntimeEvidenceError("runtime report fields differ")
            for key in sorted(_TARGET_FIELDS):
                if type(report[key]) is not str or not report[key] or not report[key].isascii():
                    raise RuntimeEvidenceError("runtime report value is invalid")
            return canonical_bytes({
                **report,
                "executable_path": runtime.executable_path,
                "executable_sha256": runtime.executable_sha256,
            })
        finally:
            self._operations.close(executable.handle)

    def _verify_runtime_identity(
        self, executable: _OpenVerifiedFile, configured_path: str
    ) -> None:
        try:
            after_execution = self._operations.fstat(executable.handle)
            path_after_execution = self._operations.lstat(configured_path)
        except OSError as exc:
            raise FileRaceError(configured_path) from exc
        if (
            type(after_execution) is not FileIdentity
            or type(path_after_execution) is not FileIdentity
            or after_execution != executable.identity_after_read
            or path_after_execution != executable.identity_after_read
        ):
            raise FileRaceError(configured_path)

    def read_bytes(self, path: str) -> bytes | None:
        """Return the configured projection for one exact v2 inventory path."""
        if type(path) is not str:
            raise PathPolicyError("requested path must be a string")
        if path == self._config.runtime.evidence_path:
            return self._runtime_evidence()
        allowed = self._project | self._metadata | self._wheels | self._artifacts
        if path not in allowed:
            raise PathPolicyError("requested path is not configured")
        raw = self._bounded_read(path)
        if raw is None or path not in self._metadata:
            return raw
        return project_metadata(raw)


__all__ = [
    "AdapterConfig",
    "AdapterError",
    "AtomicOneShotAuthority",
    "AuthenticatedWheelPrerunAdapter",
    "ConfigError",
    "FileIdentity",
    "FileRaceError",
    "FileTypeError",
    "LimitError",
    "LowLevelReadOperations",
    "MetadataError",
    "RUNTIME_FIXED_ARGV",
    "RuntimeAuthorityError",
    "RuntimeEvidenceError",
    "RuntimeExecutor",
    "VerifiedExecutable",
    "VerifiedExecutionRequest",
    "parse_config",
    "project_metadata",
]
