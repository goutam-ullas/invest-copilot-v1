"""Dormant, deterministic PMO1 Phase B execution-binding publisher.

The v15-v17 construction authority permits implementation and synthetic tests only.
The production trust roots therefore remain ``None`` and this module performs no
filesystem work at import time.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence


class BindingPublisherError(ValueError):
    """Fail-closed publisher contract violation."""


class PublicationFault(RuntimeError):
    """Synthetic fault-injection exception."""


PUBLICATION_ACTIVATION_SHA256: str | None = None
PUBLICATION_ACCEPTANCE_PATH: str | None = None
PUBLICATION_ACCEPTANCE_SHA256: str | None = None

CREATED_AT_UTC = "1970-01-01T00:00:00.000000Z"
BINDING_SHA256 = "bc9ec1606f6ae0feb6491131f0919345cf9f35e9635c8c2bc7d29795c6d9baa8"
PUBLISHER_REVIEW_SHA256: str | None = None
SHA_RE = re.compile(r"[0-9a-f]{64}")

AUTHORITY = {
    "allocation": False,
    "binding_publication": True,
    "deployment": False,
    "future_execution_gate": False,
    "historical_execution": False,
    "orders": False,
    "phase_C": False,
    "prefix_execution": False,
    "trades": False,
}

BINDING_IMPLEMENTATION_HASHES = {
    "services/api/app/fund_policy/pmo1_phase_b_prefix_v1.py": "dbbdbeb52eb64cfe5fadb852199d1c775efde265f933acb8e258629a6f0013ea",
    "services/api/app/fund_policy/pmo1_phase_b_runner_v1.py": "c735b737a8500025c4069eb4df71dd7809f2713d6bd55980c4c41d604b6122d0",
    "services/api/scripts/build_pmo1_phase_b_prefix_v1.py": "4d39e3f6ea0f7b11879c2acf8051d706c57643311c18523ebe51958fe2662545",
    "services/api/scripts/run_pmo1_phase_b_v1.py": "358e8cfa3e831246bbd5d0f3a714900f538179059a79dbf0d862f55330b23b8a",
    "services/api/tests/test_pmo1_phase_b_prefix_v1.py": "07f9280d2612b3858e3539c8e1bca2f849c6dd11dcf1918459763c5d79ecd0aa",
    "services/api/tests/test_pmo1_phase_b_runner_v1.py": "2c00b76486da99fe2808aa8651d2d6e673a9498daea6720f01d2dccf09ec89de",
    "services/api/tests/test_run_pmo1_phase_b_v1.py": "2306524cd8b7e6134e31b539f3757c5edf985d93aeaa438cd0bfd42715c8a202",
}
PUBLISHER_IMPLEMENTATION_PATHS = (
    "services/api/app/fund_policy/pmo1_phase_b_binding_publisher_v1.py",
    "services/api/scripts/publish_pmo1_phase_b_binding_v1.py",
    "services/api/tests/test_pmo1_phase_b_binding_publisher_v1.py",
    "services/api/tests/test_publish_pmo1_phase_b_binding_v1.py",
)
RUNTIME_PROVENANCE_HASHES = {
    "runtime_identity_field_sha256": "b1eaad7b35004000132768b2a02f3cfc58b0f634085eb22386db638434764ec0",
    "runtime_receipt_sha256": "1aa000bd48bd889e6ba4d0d765e843fd781620cf0fb4ea5543c36e1cc1840dea",
    "runtime_review_sha256": "cb351f22298da4208338c5677e1bf6cc3750ac8f9fa0ee011799e494015fc6b2",
    "successor_implementation_review_sha256": "f3efa8bb1fa8b7204a85e0b86e020f8ce57bb58accc3a3dacdd109b1d3186a06",
}
BINDING_VALUE = {
    "artifact": "PMO1_phase_B_prefix_execution_binding_v1",
    "construction_authority_sha256": "58be4c74104c5c5b0c85043598229ba3c0bca777c7a38b99b07d37df3481f549",
    "implementation_hashes": BINDING_IMPLEMENTATION_HASHES,
    "reviewed_at_utc": "2026-08-12T22:31:56.000000Z",
    "runtime_identity_sha256": "b1eaad7b35004000132768b2a02f3cfc58b0f634085eb22386db638434764ec0",
    "schema_version": "1.0",
}

STATE_NAMES = {
    "000": "STARTED",
    "010": "BINDING_PENDING",
    "020": "BINDING_COMPLETE",
    "030": "RECEIPT_PENDING",
    "040": "PUBLIC_COMPLETE",
    "900": "PUBLIC_FAILED",
}
STATE_IDENTIFIER_ROOT = "services/api/.fund-account-truth/demo_fund"
STATE_IDENTIFIERS = {
    ordinal: f"{STATE_IDENTIFIER_ROOT}/pmo1-phase-b-binding-v1.state-{ordinal}.json"
    for ordinal in STATE_NAMES
}
SUCCESS_ORDINALS = ("000", "010", "020", "030", "040")
OUTPUT_KEYS = {
    "000": {"binding_implementation_hashes", "binding_sha256", "publication_acceptance_sha256", "publisher_implementation_hashes", "runtime_provenance_hashes"},
    "010": {"binding_pending_bytes", "binding_pending_sha256"},
    "020": {"binding_bytes", "binding_sha256"},
    "030": {"public_receipt_pending_bytes", "public_receipt_pending_sha256"},
    "040": {"public_receipt_bytes", "public_receipt_sha256"},
    "900": {"failure_receipt_bytes", "failure_receipt_sha256"},
}
STATE_KEYS = {
    "artifact", "attempt_id", "authority", "created_at_utc",
    "embedded_public_artifact", "ordinal", "output_hashes",
    "predecessor_path", "predecessor_sha256", "schema_version", "state",
}
ERROR_CLASSES = (
    "AUTHORITY_MISMATCH", "IMPLEMENTATION_MISMATCH", "RUNTIME_MISMATCH",
    "PROVENANCE_MISMATCH", "BINDING_MISMATCH", "OUTPUT_COLLISION",
    "STATE_MISMATCH", "PUBLICATION_FAILURE",
)
STAGES = (
    "PRECONDITION", "PROVENANCE", "STATE_PUBLICATION",
    "BINDING_PUBLICATION", "RECEIPT_PUBLICATION", "RECOVERY",
)
CLASS_STAGE = {
    "AUTHORITY_MISMATCH": "PRECONDITION",
    "IMPLEMENTATION_MISMATCH": "PRECONDITION",
    "RUNTIME_MISMATCH": "PROVENANCE",
    "PROVENANCE_MISMATCH": "PROVENANCE",
    "BINDING_MISMATCH": "BINDING_PUBLICATION",
    "OUTPUT_COLLISION": "PRECONDITION",
    "STATE_MISMATCH": "RECOVERY",
}
PUBLICATION_FAILURE_STAGES = {
    "STATE_PUBLICATION", "BINDING_PUBLICATION", "RECEIPT_PUBLICATION", "RECOVERY",
}


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_json(value: object) -> bytes:
    try:
        raw = json.dumps(
            value, allow_nan=False, ensure_ascii=True, sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise BindingPublisherError("canonical JSON differs") from exc
    if parse_canonical(raw) != value:
        raise BindingPublisherError("canonical JSON round trip differs")
    return raw


def parse_canonical(raw: bytes) -> object:
    if type(raw) is not bytes or not raw.endswith(b"\n") or raw.endswith(b"\n\n") or b"\r" in raw:
        raise BindingPublisherError("canonical JSON framing differs")

    def unique(pairs: Sequence[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise BindingPublisherError("duplicate JSON key")
            result[key] = value
        return result

    try:
        value = json.loads(raw, object_pairs_hook=unique)
        check = json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError, UnicodeEncodeError) as exc:
        raise BindingPublisherError("canonical JSON parse differs") from exc
    if check != raw:
        raise BindingPublisherError("canonical JSON bytes differ")
    return value


BINDING_BYTES = canonical_json(BINDING_VALUE)
if sha256(BINDING_BYTES) != BINDING_SHA256:
    raise RuntimeError("compiled PMO1 Phase B binding hash differs")


def _require_sha(value: object, label: str) -> str:
    if not isinstance(value, str) or SHA_RE.fullmatch(value) is None:
        raise BindingPublisherError(f"{label} hash differs")
    return value


def _require_positive_int(value: object, label: str) -> int:
    if type(value) is not int or value <= 0:
        raise BindingPublisherError(f"{label} byte count differs")
    return value


def _require_exact_hash_map(value: object, expected: Mapping[str, str], label: str) -> None:
    if type(value) is not dict or value != dict(expected):
        raise BindingPublisherError(f"{label} differs")
    for item in value.values():
        _require_sha(item, label)


def validate_publisher_hashes(value: object) -> dict[str, str]:
    if type(value) is not dict or tuple(sorted(value)) != tuple(sorted(PUBLISHER_IMPLEMENTATION_PATHS)):
        raise BindingPublisherError("publisher implementation hash keys differ")
    result = {str(key): _require_sha(item, "publisher implementation") for key, item in value.items()}
    return result


def validate_file_bindings(file_bytes: Mapping[str, bytes], expected_hashes: Mapping[str, str], label: str) -> None:
    if type(file_bytes) is not dict or set(file_bytes) != set(expected_hashes):
        raise BindingPublisherError(f"{label} file family differs")
    for path, expected in expected_hashes.items():
        _require_sha(expected, label)
        raw = file_bytes[path]
        if type(raw) is not bytes or sha256(raw) != expected:
            raise BindingPublisherError(f"{label} file hash differs")


def validate_binding_implementation_bytes(file_bytes: Mapping[str, bytes]) -> None:
    validate_file_bindings(file_bytes, BINDING_IMPLEMENTATION_HASHES, "binding implementation")


def validate_publisher_implementation_bytes(
    file_bytes: Mapping[str, bytes], expected_hashes: Mapping[str, str],
) -> None:
    validated = validate_publisher_hashes(expected_hashes)
    validate_file_bindings(file_bytes, validated, "publisher implementation")


def validate_runtime_provenance(
    runtime_receipt_raw: bytes,
    runtime_review_raw: bytes,
    successor_review_raw: bytes,
) -> None:
    if sha256(runtime_receipt_raw) != RUNTIME_PROVENANCE_HASHES["runtime_receipt_sha256"]:
        raise BindingPublisherError("runtime receipt provenance differs")
    if sha256(runtime_review_raw) != RUNTIME_PROVENANCE_HASHES["runtime_review_sha256"]:
        raise BindingPublisherError("runtime review provenance differs")
    if sha256(successor_review_raw) != RUNTIME_PROVENANCE_HASHES["successor_implementation_review_sha256"]:
        raise BindingPublisherError("successor review provenance differs")
    receipt = parse_canonical(runtime_receipt_raw)
    parse_canonical(runtime_review_raw)
    parse_canonical(successor_review_raw)
    if type(receipt) is not dict or "runtime_identity" not in receipt:
        raise BindingPublisherError("runtime identity field is absent")
    if sha256(canonical_json(receipt["runtime_identity"])) != RUNTIME_PROVENANCE_HASHES["runtime_identity_field_sha256"]:
        raise BindingPublisherError("runtime identity field differs")


def publication_attempt_id(acceptance_sha256: str) -> str:
    acceptance = _require_sha(acceptance_sha256, "publication acceptance")
    return sha256(f"PMO1B_BINDING_PUBLISH_V1|{BINDING_SHA256}|{acceptance}".encode("ascii"))


def select_failure(faults: Sequence[tuple[str, str]], *, committed_predecessor_mismatch: bool = False) -> tuple[str, str]:
    if committed_predecessor_mismatch:
        return "STATE_MISMATCH", "RECOVERY"
    normalized: set[tuple[str, str]] = set()
    for error_class, stage in faults:
        if error_class not in ERROR_CLASSES or stage not in STAGES:
            raise BindingPublisherError("failure enum differs")
        if error_class == "PUBLICATION_FAILURE" and stage not in PUBLICATION_FAILURE_STAGES:
            raise BindingPublisherError("publication failure stage differs")
        expected = stage if error_class == "PUBLICATION_FAILURE" else CLASS_STAGE[error_class]
        if expected != stage:
            raise BindingPublisherError("failure class-stage mapping differs")
        normalized.add((error_class, stage))
    if not normalized:
        raise BindingPublisherError("failure set is empty")
    return min(normalized, key=lambda item: (STAGES.index(item[1]), ERROR_CLASSES.index(item[0])))


def validate_publication_request(value: object, publisher_hashes: Mapping[str, str], review_sha256: str) -> None:
    expected = {
        "artifact": "PMO1_phase_B_binding_v1_publication_owner_decision_request",
        "authority_requested": AUTHORITY,
        "binding_sha256": BINDING_SHA256,
        "publisher_implementation_hashes": dict(publisher_hashes),
        "publisher_implementation_review_sha256": review_sha256,
        "schema_version": "1.0",
        "status": "owner_decision_required",
    }
    if value != expected:
        raise BindingPublisherError("publication request differs")
    validate_publisher_hashes(publisher_hashes)
    _require_sha(review_sha256, "publisher review")


def validate_acceptance(
    value: object,
    *,
    request_bytes: bytes,
    publisher_hashes: Mapping[str, str],
    review_sha256: str,
) -> None:
    request = parse_canonical(request_bytes)
    validate_publication_request(request, publisher_hashes, review_sha256)
    if type(value) is not dict or set(value) != {
        "artifact", "authority", "publication_request_sha256",
        "publisher_implementation_hashes", "publisher_implementation_review_sha256",
        "schema_version", "status",
    }:
        raise BindingPublisherError("publication acceptance schema differs")
    expected = {
        "artifact": "PMO1_phase_B_binding_v1_publication_owner_acceptance",
        "authority": AUTHORITY,
        "publication_request_sha256": sha256(request_bytes),
        "publisher_implementation_hashes": dict(publisher_hashes),
        "publisher_implementation_review_sha256": review_sha256,
        "schema_version": "1.0",
        "status": "accepted_for_exactly_one_binding_publication",
    }
    if value != expected:
        raise BindingPublisherError("publication acceptance differs")
    validate_publisher_hashes(value["publisher_implementation_hashes"])
    _require_sha(value["publisher_implementation_review_sha256"], "publisher review")


@dataclass(frozen=True)
class PublicationIdentity:
    acceptance_sha256: str
    publisher_hashes: Mapping[str, str]
    publisher_review_sha256: str

    def __post_init__(self) -> None:
        _require_sha(self.acceptance_sha256, "publication acceptance")
        validate_publisher_hashes(self.publisher_hashes)
        _require_sha(self.publisher_review_sha256, "publisher review")

    @property
    def attempt_id(self) -> str:
        return publication_attempt_id(self.acceptance_sha256)


@dataclass(frozen=True)
class PublicationLayout:
    state_root: Path
    binding_pending: Path
    binding_final: Path
    receipt_pending: Path
    receipt_final: Path
    failure_pending: Path
    failure_final: Path
    state_identifier_root: str = STATE_IDENTIFIER_ROOT

    def __post_init__(self) -> None:
        for value in (
            self.state_root, self.binding_pending, self.binding_final,
            self.receipt_pending, self.receipt_final,
            self.failure_pending, self.failure_final,
        ):
            if not value.is_absolute():
                raise BindingPublisherError("filesystem publication path must be absolute")
        if self.state_identifier_root != STATE_IDENTIFIER_ROOT:
            raise BindingPublisherError("governed state identifier root differs")

    def state_final(self, ordinal: str) -> Path:
        if ordinal not in STATE_NAMES:
            raise BindingPublisherError("state ordinal differs")
        return self.state_root / f"pmo1-phase-b-binding-v1.state-{ordinal}.json"

    def state_pending(self, ordinal: str) -> Path:
        if ordinal not in STATE_NAMES:
            raise BindingPublisherError("state ordinal differs")
        return self.state_root / f".pmo1-phase-b-binding-v1.state-{ordinal}.json.pending"

    def state_identifier(self, ordinal: str) -> str:
        if ordinal not in STATE_NAMES:
            raise BindingPublisherError("state ordinal differs")
        return STATE_IDENTIFIERS[ordinal]

    def all_paths(self) -> tuple[Path, ...]:
        states = tuple(self.state_final(item) for item in STATE_NAMES) + tuple(self.state_pending(item) for item in STATE_NAMES)
        return states + (
            self.binding_pending, self.binding_final, self.receipt_pending,
            self.receipt_final, self.failure_pending, self.failure_final,
        )


PRODUCTION_LAYOUT = PublicationLayout(
    state_root=Path("${PROJECT_ROOT}/services/api/.fund-account-truth/demo_fund"),
    binding_pending=Path("${PROJECT_ROOT}/services/api/.fund-account-truth/demo_fund/.pmo1-phase-b-prefix-execution-binding-v1.json.pending"),
    binding_final=Path("${PROJECT_ROOT}/services/api/.fund-account-truth/demo_fund/pmo1-phase-b-prefix-execution-binding-v1.json"),
    receipt_pending=Path("${PROJECT_ROOT}/docs/fund/.PMO1-phase-B-binding-v1-publication-public-receipt-2026-08-13.json.pending"),
    receipt_final=Path("${PROJECT_ROOT}/docs/fund/PMO1-phase-B-binding-v1-publication-public-receipt-2026-08-13.json"),
    failure_pending=Path("${PROJECT_ROOT}/docs/fund/.PMO1-phase-B-binding-v1-publication-failure-receipt-2026-08-13.json.pending"),
    failure_final=Path("${PROJECT_ROOT}/docs/fund/PMO1-phase-B-binding-v1-publication-failure-receipt-2026-08-13.json"),
)


class DescriptorFS:
    """Absolute-path operations through authenticated, no-follow directory FDs."""

    def __init__(self, fault: Callable[[str], None] | None = None) -> None:
        self.fault = fault or (lambda _point: None)
        self._parent_identities: dict[str, tuple[int, int]] = {}

    def _walk_parent(self, path: Path) -> tuple[int, str]:
        if not path.is_absolute() or path.name in {"", ".", ".."}:
            raise BindingPublisherError("publication path differs")
        components = path.parts[1:-1]
        descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            for component in components:
                if component in {"", ".", ".."}:
                    raise BindingPublisherError("publication path component differs")
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=descriptor)
                child_info = os.fstat(child)
                path_info = os.stat(component, dir_fd=descriptor, follow_symlinks=False)
                if (child_info.st_dev, child_info.st_ino) != (path_info.st_dev, path_info.st_ino):
                    os.close(child)
                    raise BindingPublisherError("publication directory identity differs")
                os.close(descriptor)
                descriptor = child
            return descriptor, path.name
        except BaseException:
            os.close(descriptor)
            raise

    @staticmethod
    def _identity(descriptor: int) -> tuple[int, int]:
        info = os.fstat(descriptor)
        if not stat.S_ISDIR(info.st_mode):
            raise BindingPublisherError("publication parent is not a directory")
        return info.st_dev, info.st_ino

    def bind_paths(self, paths: Sequence[Path]) -> None:
        for path in paths:
            key = str(path.parent)
            descriptor, _name = self._walk_parent(path)
            try:
                observed = self._identity(descriptor)
                expected = self._parent_identities.setdefault(key, observed)
                if observed != expected:
                    raise BindingPublisherError("governed parent identity differs")
            finally:
                os.close(descriptor)

    def _parent(self, path: Path) -> tuple[int, str]:
        descriptor, name = self._walk_parent(path)
        key = str(path.parent)
        observed = self._identity(descriptor)
        expected = self._parent_identities.setdefault(key, observed)
        if observed != expected:
            os.close(descriptor)
            raise BindingPublisherError("governed parent identity differs")
        return descriptor, name

    def _reauthenticate_parent(self, path: Path, held_descriptor: int) -> None:
        key = str(path.parent)
        expected = self._parent_identities.get(key)
        if expected is None or self._identity(held_descriptor) != expected:
            raise BindingPublisherError("held governed parent identity differs")
        current, _name = self._walk_parent(path)
        try:
            if self._identity(current) != expected:
                raise BindingPublisherError("governed parent pathname was replaced")
        finally:
            os.close(current)

    def _reauthenticate_file(self, path: Path, parent: int, descriptor: int) -> None:
        self._reauthenticate_parent(path, parent)
        info = os.fstat(descriptor)
        path_info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino):
            raise BindingPublisherError("governed file identity differs")

    def exists(self, path: Path) -> bool:
        parent, name = self._parent(path)
        try:
            try:
                os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return False
            return True
        finally:
            os.close(parent)

    def read(self, path: Path, mode: int) -> bytes:
        parent, name = self._parent(path)
        try:
            return self._read_at(parent, name, mode)
        finally:
            os.close(parent)

    def _read_at(self, parent: int, name: str, mode: int) -> bytes:
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        except FileNotFoundError as exc:
            raise BindingPublisherError("published file is missing") from exc
        try:
            info = os.fstat(descriptor)
            path_info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode:
                raise BindingPublisherError("published file mode or type differs")
            if (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino):
                raise BindingPublisherError("published file identity differs")
            chunks: list[bytes] = []
            remaining = info.st_size
            while remaining:
                chunk = os.read(descriptor, min(1 << 20, remaining))
                if not chunk:
                    raise BindingPublisherError("published file ended early")
                chunks.append(chunk)
                remaining -= len(chunk)
            if os.read(descriptor, 1):
                raise BindingPublisherError("published file size changed")
            return b"".join(chunks)
        finally:
            os.close(descriptor)

    def ensure_pending(self, path: Path, raw: bytes, mode: int, label: str) -> None:
        parent, name = self._parent(path)
        try:
            try:
                descriptor = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
                info = os.fstat(descriptor)
                existing = b""
                while len(existing) < info.st_size:
                    existing += os.read(descriptor, info.st_size - len(existing))
                if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode or not raw.startswith(existing):
                    raise BindingPublisherError(f"{label} pending bytes conflict")
                os.lseek(descriptor, len(existing), os.SEEK_SET)
            except FileNotFoundError:
                self.fault(f"before_{label}_create")
                self._reauthenticate_parent(path, parent)
                descriptor = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=parent)
                os.fchmod(descriptor, mode)
                self.fault(f"after_{label}_create")
                self._reauthenticate_file(path, parent, descriptor)
                existing = b""
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode:
                    raise BindingPublisherError(f"{label} pending mode differs")
                offset = len(existing)
                while offset < len(raw):
                    self.fault(f"before_{label}_write")
                    self._reauthenticate_file(path, parent, descriptor)
                    written = os.write(descriptor, raw[offset:])
                    if written <= 0:
                        raise BindingPublisherError(f"{label} write made no progress")
                    offset += written
                    self.fault(f"after_{label}_write")
                    self._reauthenticate_file(path, parent, descriptor)
                self.fault(f"before_{label}_fsync")
                self._reauthenticate_file(path, parent, descriptor)
                os.fsync(descriptor)
                self.fault(f"after_{label}_fsync")
                self._reauthenticate_file(path, parent, descriptor)
            finally:
                os.close(descriptor)
            self.fault(f"before_{label}_parent_fsync")
            self._reauthenticate_parent(path, parent)
            os.fsync(parent)
            self.fault(f"after_{label}_parent_fsync")
            self._reauthenticate_parent(path, parent)
        finally:
            os.close(parent)

    def promote(self, pending: Path, final: Path, raw: bytes, mode: int, label: str) -> None:
        source_parent, source_name = self._parent(pending)
        destination_parent, destination_name = self._parent(final)
        try:
            if pending.parent != final.parent or self._identity(source_parent) != self._identity(destination_parent):
                raise BindingPublisherError(f"{label} cross-parent substitution")
            pending_raw = self._read_at(source_parent, source_name, mode)
            if pending_raw != raw:
                raise BindingPublisherError(f"{label} pending bytes differ")
            self.fault(f"before_{label}_link")
            self._reauthenticate_parent(pending, source_parent)
            self._reauthenticate_parent(final, destination_parent)
            try:
                os.link(source_name, destination_name, src_dir_fd=source_parent, dst_dir_fd=destination_parent, follow_symlinks=False)
            except FileExistsError:
                if self._read_at(destination_parent, destination_name, mode) != raw:
                    raise BindingPublisherError(f"{label} final collision")
            self.fault(f"after_{label}_link")
            self._reauthenticate_parent(pending, source_parent)
            self._reauthenticate_parent(final, destination_parent)
            if self._read_at(destination_parent, destination_name, mode) != raw:
                raise BindingPublisherError(f"{label} final bytes differ")
            self.fault(f"before_{label}_final_parent_fsync")
            self._reauthenticate_parent(final, destination_parent)
            os.fsync(destination_parent)
            self.fault(f"after_{label}_final_parent_fsync")
            self._reauthenticate_parent(final, destination_parent)
            self.fault(f"before_{label}_unlink")
            self._reauthenticate_parent(pending, source_parent)
            try:
                os.unlink(source_name, dir_fd=source_parent)
            except FileNotFoundError:
                pass
            self.fault(f"after_{label}_unlink")
            self._reauthenticate_parent(pending, source_parent)
            self.fault(f"before_{label}_pending_parent_fsync")
            self._reauthenticate_parent(pending, source_parent)
            os.fsync(source_parent)
            self.fault(f"after_{label}_pending_parent_fsync")
            self._reauthenticate_parent(pending, source_parent)
        finally:
            os.close(source_parent)
            os.close(destination_parent)


def success_receipt(identity: PublicationIdentity) -> dict[str, object]:
    return {
        "active_weight": 0,
        "artifact": "PMO1_phase_B_binding_v1_publication_public_receipt",
        "attempt_id": identity.attempt_id,
        "authority": AUTHORITY,
        "binding_implementation_hashes": BINDING_IMPLEMENTATION_HASHES,
        "binding_sha256": BINDING_SHA256,
        "publication_acceptance_sha256": identity.acceptance_sha256,
        "publisher_implementation_hashes": dict(identity.publisher_hashes),
        "publisher_implementation_review_sha256": identity.publisher_review_sha256,
        "runtime_provenance_hashes": RUNTIME_PROVENANCE_HASHES,
        "schema_version": "1.0",
        "status": "completed_pending_terminal_review",
    }


def failure_receipt(identity: PublicationIdentity, error_class: str, failed_stage: str) -> dict[str, object]:
    selected = select_failure(((error_class, failed_stage),))
    return {
        "active_weight": 0,
        "artifact": "PMO1_phase_B_binding_v1_publication_failure_receipt",
        "attempt_id": identity.attempt_id,
        "authority": AUTHORITY,
        "error_class": selected[0],
        "error_message_sha256": sha256(f"{selected[0]}:{selected[1]}".encode("ascii")),
        "failed_stage": selected[1],
        "publication_acceptance_sha256": identity.acceptance_sha256,
        "schema_version": "1.0",
        "status": "failed",
    }


def validate_success(value: object, identity: PublicationIdentity) -> None:
    if value != success_receipt(identity):
        raise BindingPublisherError("success receipt differs")


def validate_failure(value: object, identity: PublicationIdentity) -> None:
    if type(value) is not dict or set(value) != {
        "active_weight", "artifact", "attempt_id", "authority", "error_class",
        "error_message_sha256", "failed_stage", "publication_acceptance_sha256",
        "schema_version", "status",
    }:
        raise BindingPublisherError("failure receipt schema differs")
    expected = failure_receipt(identity, str(value["error_class"]), str(value["failed_stage"]))
    if value != expected:
        raise BindingPublisherError("failure receipt differs")


def state_value(
    ordinal: str,
    identity: PublicationIdentity,
    output_hashes: Mapping[str, object],
    predecessor_path: str | None,
    predecessor_sha256: str | None,
    embedded: object = None,
) -> dict[str, object]:
    return {
        "artifact": "PMO1_phase_B_binding_publisher_v1_state",
        "attempt_id": identity.attempt_id,
        "authority": AUTHORITY,
        "created_at_utc": CREATED_AT_UTC,
        "embedded_public_artifact": embedded,
        "ordinal": ordinal,
        "output_hashes": dict(output_hashes),
        "predecessor_path": predecessor_path,
        "predecessor_sha256": predecessor_sha256,
        "schema_version": "1.0",
        "state": STATE_NAMES[ordinal],
    }


def validate_state(
    value: object,
    *,
    ordinal: str,
    identity: PublicationIdentity,
    predecessor_path: str | None,
    predecessor_raw: bytes | None,
) -> None:
    if type(value) is not dict or set(value) != STATE_KEYS:
        raise BindingPublisherError("state schema differs")
    if value["artifact"] != "PMO1_phase_B_binding_publisher_v1_state" or value["schema_version"] != "1.0":
        raise BindingPublisherError("state artifact differs")
    if value["attempt_id"] != identity.attempt_id or value["authority"] != AUTHORITY or value["created_at_utc"] != CREATED_AT_UTC:
        raise BindingPublisherError("state identity differs")
    if value["ordinal"] != ordinal or value["state"] != STATE_NAMES[ordinal]:
        raise BindingPublisherError("state ordinal differs")
    if type(value["output_hashes"]) is not dict or set(value["output_hashes"]) != OUTPUT_KEYS[ordinal]:
        raise BindingPublisherError("state output schema differs")
    if predecessor_raw is None:
        if ordinal != "000" or value["predecessor_path"] is not None or value["predecessor_sha256"] is not None:
            raise BindingPublisherError("initial predecessor differs")
    else:
        legal_predecessors = {
            "010": {STATE_IDENTIFIERS["000"]},
            "020": {STATE_IDENTIFIERS["010"]},
            "030": {STATE_IDENTIFIERS["020"]},
            "040": {STATE_IDENTIFIERS["030"]},
            "900": {STATE_IDENTIFIERS[item] for item in ("000", "010", "020", "030")},
        }
        if ordinal not in legal_predecessors or value["predecessor_path"] not in legal_predecessors[ordinal]:
            raise BindingPublisherError("state predecessor literal differs")
        if value["predecessor_path"] != predecessor_path or value["predecessor_sha256"] != sha256(predecessor_raw):
            raise BindingPublisherError("state predecessor differs")
    output = value["output_hashes"]
    if ordinal == "000":
        if output != {
            "binding_implementation_hashes": BINDING_IMPLEMENTATION_HASHES,
            "binding_sha256": BINDING_SHA256,
            "publication_acceptance_sha256": identity.acceptance_sha256,
            "publisher_implementation_hashes": dict(identity.publisher_hashes),
            "runtime_provenance_hashes": RUNTIME_PROVENANCE_HASHES,
        }:
            raise BindingPublisherError("state 000 identities differ")
    elif ordinal in {"010", "020", "030", "040", "900"}:
        for key, item in output.items():
            if key.endswith("_bytes"):
                _require_positive_int(item, key)
            else:
                _require_sha(item, key)
        exact_output: dict[str, object] | None = None
        if ordinal == "010":
            exact_output = {"binding_pending_bytes": len(BINDING_BYTES), "binding_pending_sha256": BINDING_SHA256}
        elif ordinal == "020":
            exact_output = {"binding_bytes": len(BINDING_BYTES), "binding_sha256": BINDING_SHA256}
        elif ordinal == "030":
            receipt = canonical_json(success_receipt(identity))
            exact_output = {"public_receipt_pending_bytes": len(receipt), "public_receipt_pending_sha256": sha256(receipt)}
        elif ordinal == "040":
            receipt = canonical_json(success_receipt(identity))
            exact_output = {"public_receipt_bytes": len(receipt), "public_receipt_sha256": sha256(receipt)}
        elif ordinal == "900" and type(value["embedded_public_artifact"]) is dict:
            receipt = canonical_json(value["embedded_public_artifact"])
            exact_output = {"failure_receipt_bytes": len(receipt), "failure_receipt_sha256": sha256(receipt)}
        if exact_output is not None and output != exact_output:
            raise BindingPublisherError(f"state {ordinal} output binding differs")
    if ordinal == "030":
        validate_success(value["embedded_public_artifact"], identity)
    elif ordinal == "900":
        validate_failure(value["embedded_public_artifact"], identity)
    elif value["embedded_public_artifact"] is not None:
        raise BindingPublisherError("unexpected embedded artifact")


class BindingPublisher:
    """Purely parameterized machinery used by synthetic tests and a future successor."""

    def __init__(
        self,
        layout: PublicationLayout,
        identity: PublicationIdentity,
        *,
        filesystem: DescriptorFS | None = None,
    ) -> None:
        self.layout = layout
        self.identity = identity
        self.fs = filesystem or DescriptorFS()

    def _bind_governed_parents(self) -> None:
        self.fs.bind_paths(self.layout.all_paths())

    def _state_raw(self, ordinal: str, output: Mapping[str, object], previous: tuple[str, bytes] | None, embedded: object = None) -> bytes:
        previous_path = None if previous is None else self.layout.state_identifier(previous[0])
        value = state_value(
            ordinal, self.identity, output, previous_path,
            None if previous is None else sha256(previous[1]), embedded,
        )
        raw = canonical_json(value)
        validate_state(
            value, ordinal=ordinal, identity=self.identity,
            predecessor_path=previous_path,
            predecessor_raw=None if previous is None else previous[1],
        )
        return raw

    def _publish_state(self, ordinal: str, raw: bytes) -> None:
        self.fs.ensure_pending(self.layout.state_pending(ordinal), raw, 0o600, f"state_{ordinal}")
        self.fs.promote(self.layout.state_pending(ordinal), self.layout.state_final(ordinal), raw, 0o600, f"state_{ordinal}")

    def _read_states(self) -> list[tuple[str, bytes, dict[str, object]]]:
        states: list[tuple[str, bytes, dict[str, object]]] = []
        for ordinal in SUCCESS_ORDINALS:
            path = self.layout.state_final(ordinal)
            if not self.fs.exists(path):
                break
            raw = self.fs.read(path, 0o600)
            value = parse_canonical(raw)
            previous = states[-1] if states else None
            validate_state(
                value, ordinal=ordinal, identity=self.identity,
                predecessor_path=None if previous is None else self.layout.state_identifier(previous[0]),
                predecessor_raw=None if previous is None else previous[1],
            )
            states.append((ordinal, raw, value))  # type: ignore[arg-type]
        for ordinal in SUCCESS_ORDINALS[len(states):]:
            if self.fs.exists(self.layout.state_final(ordinal)):
                raise BindingPublisherError("state chain is not contiguous")
        return states

    def require_fresh(self) -> None:
        self._bind_governed_parents()
        if any(self.fs.exists(path) for path in self.layout.all_paths()):
            raise BindingPublisherError("publisher namespace collision")

    def start(self) -> bytes:
        self._bind_governed_parents()
        raw = self._state_raw("000", {
            "binding_implementation_hashes": BINDING_IMPLEMENTATION_HASHES,
            "binding_sha256": BINDING_SHA256,
            "publication_acceptance_sha256": self.identity.acceptance_sha256,
            "publisher_implementation_hashes": dict(self.identity.publisher_hashes),
            "runtime_provenance_hashes": RUNTIME_PROVENANCE_HASHES,
        }, None)
        collisions = tuple(
            path for path in self.layout.all_paths()
            if path != self.layout.state_pending("000") and self.fs.exists(path)
        )
        if collisions:
            raise BindingPublisherError("publisher namespace collision")
        if self.fs.exists(self.layout.state_pending("000")):
            pending = self.fs.read(self.layout.state_pending("000"), 0o600)
            if not raw.startswith(pending):
                raise BindingPublisherError("state 000 pending bytes conflict")
        self._publish_state("000", raw)
        return raw

    def recover(self) -> str:
        self._bind_governed_parents()
        states = self._read_states()
        if not states:
            self._validate_fresh_topology()
            return "FRESH"
        if self.fs.exists(self.layout.state_final("900")):
            raw = self.fs.read(self.layout.state_final("900"), 0o600)
            value = parse_canonical(raw)
            previous = states[-1]
            if previous[0] == "040":
                raise BindingPublisherError("illegal terminal state transition")
            validate_state(
                value, ordinal="900", identity=self.identity,
                predecessor_path=self.layout.state_identifier(previous[0]), predecessor_raw=previous[1],
            )
            embedded = canonical_json(value["embedded_public_artifact"])  # type: ignore[index]
            if self.fs.read(self.layout.failure_final, 0o644) != embedded:
                raise BindingPublisherError("terminal failure receipt differs")
            self._validate_terminal_finals(states, ("900", raw, value))  # type: ignore[arg-type]
            self._validate_terminal_pending_residue(states, ("900", raw, value))  # type: ignore[arg-type]
            return "PUBLIC_FAILED"
        highest, previous_raw, previous_value = states[-1]
        if highest == "040":
            receipt = canonical_json(states[-2][2]["embedded_public_artifact"])
            if self.fs.read(self.layout.receipt_final, 0o644) != receipt or self.fs.read(self.layout.binding_final, 0o600) != BINDING_BYTES:
                raise BindingPublisherError("terminal success output differs")
            self._validate_terminal_finals(states, None)
            self._validate_terminal_pending_residue(states, None)
            return "PUBLIC_COMPLETE"
        failure_candidates = self._validate_nonterminal_topology(states)
        if self.fs.exists(self.layout.failure_pending) or self.fs.exists(self.layout.failure_final):
            return self._recover_interrupted_failure(states, failure_candidates)
        if highest == "000":
            self.fs.ensure_pending(self.layout.binding_pending, BINDING_BYTES, 0o600, "binding")
            state010 = self._state_raw("010", {
                "binding_pending_bytes": len(BINDING_BYTES), "binding_pending_sha256": BINDING_SHA256,
            }, (highest, previous_raw))
            self._publish_state("010", state010)
            return self.recover()
        if highest == "010":
            output = previous_value["output_hashes"]
            if self.fs.exists(self.layout.binding_pending):
                pending = self.fs.read(self.layout.binding_pending, 0o600)
                if len(pending) != output["binding_pending_bytes"] or sha256(pending) != output["binding_pending_sha256"] or pending != BINDING_BYTES:
                    raise BindingPublisherError("state-bound binding pending differs")
                self.fs.promote(self.layout.binding_pending, self.layout.binding_final, BINDING_BYTES, 0o600, "binding")
            elif self.fs.read(self.layout.binding_final, 0o600) != BINDING_BYTES:
                raise BindingPublisherError("state-bound final binding differs")
            state020 = self._state_raw("020", {
                "binding_bytes": len(BINDING_BYTES), "binding_sha256": BINDING_SHA256,
            }, (highest, previous_raw))
            self._publish_state("020", state020)
            return self.recover()
        if highest == "020":
            if self.fs.read(self.layout.binding_final, 0o600) != BINDING_BYTES:
                raise BindingPublisherError("state-bound final binding differs")
            receipt = canonical_json(success_receipt(self.identity))
            self.fs.ensure_pending(self.layout.receipt_pending, receipt, 0o644, "receipt")
            state030 = self._state_raw("030", {
                "public_receipt_pending_bytes": len(receipt), "public_receipt_pending_sha256": sha256(receipt),
            }, (highest, previous_raw), success_receipt(self.identity))
            self._publish_state("030", state030)
            return self.recover()
        if highest == "030":
            receipt = canonical_json(previous_value["embedded_public_artifact"])
            output = previous_value["output_hashes"]
            if self.fs.exists(self.layout.receipt_pending):
                pending = self.fs.read(self.layout.receipt_pending, 0o644)
                if len(pending) != output["public_receipt_pending_bytes"] or sha256(pending) != output["public_receipt_pending_sha256"] or pending != receipt:
                    raise BindingPublisherError("state-bound receipt pending differs")
                self.fs.promote(self.layout.receipt_pending, self.layout.receipt_final, receipt, 0o644, "receipt")
            elif self.fs.read(self.layout.receipt_final, 0o644) != receipt:
                raise BindingPublisherError("state-bound final receipt differs")
            state040 = self._state_raw("040", {
                "public_receipt_bytes": len(receipt), "public_receipt_sha256": sha256(receipt),
            }, (highest, previous_raw))
            self._publish_state("040", state040)
            return "PUBLIC_COMPLETE"
        raise BindingPublisherError("unreachable state")

    def _optional_prefix(self, path: Path, expected: bytes, mode: int, label: str) -> bytes | None:
        if not self.fs.exists(path):
            return None
        observed = self.fs.read(path, mode)
        if not expected.startswith(observed):
            raise BindingPublisherError(f"{label} topology bytes conflict")
        return observed

    def _optional_exact(self, path: Path, expected: bytes, mode: int, label: str) -> bytes | None:
        observed = self._optional_prefix(path, expected, mode, label)
        if observed is not None and observed != expected:
            raise BindingPublisherError(f"{label} topology bytes are incomplete")
        return observed

    def _validate_fresh_topology(self) -> None:
        state000 = self._state_raw("000", {
            "binding_implementation_hashes": BINDING_IMPLEMENTATION_HASHES,
            "binding_sha256": BINDING_SHA256,
            "publication_acceptance_sha256": self.identity.acceptance_sha256,
            "publisher_implementation_hashes": dict(self.identity.publisher_hashes),
            "runtime_provenance_hashes": RUNTIME_PROVENANCE_HASHES,
        }, None)
        self._optional_prefix(self.layout.state_pending("000"), state000, 0o600, "fresh state 000")
        for path in self.layout.all_paths():
            if path != self.layout.state_pending("000") and self.fs.exists(path):
                raise BindingPublisherError("artifact is not reachable from FRESH")

    def _validate_failure_residue(
        self, states: Sequence[tuple[str, bytes, dict[str, object]]],
    ) -> tuple[bytes, ...]:
        possible_failures = tuple(
            canonical_json(failure_receipt(self.identity, error_class, stage))
            for error_class in ERROR_CLASSES
            for stage in STAGES
            if (
                (error_class == "PUBLICATION_FAILURE" and stage in PUBLICATION_FAILURE_STAGES)
                or (error_class != "PUBLICATION_FAILURE" and CLASS_STAGE[error_class] == stage)
            )
        )
        pending_raw: bytes | None = None
        matching_candidates: tuple[bytes, ...] = ()
        failure_value: dict[str, object] | None = None
        final_raw: bytes | None = None
        if self.fs.exists(self.layout.failure_pending):
            pending_raw = self.fs.read(self.layout.failure_pending, 0o644)
            matching_candidates = tuple(
                candidate for candidate in possible_failures if candidate.startswith(pending_raw)
            )
            if not matching_candidates:
                raise BindingPublisherError("failure pending topology bytes differ")
            if pending_raw and pending_raw not in matching_candidates and len(matching_candidates) != 1:
                raise BindingPublisherError("failure pending bytes conflict: prefix is ambiguous")
            if pending_raw:
                try:
                    parsed = parse_canonical(pending_raw)
                except BindingPublisherError:
                    parsed = None
                if parsed is not None:
                    validate_failure(parsed, self.identity)
                    failure_value = parsed  # type: ignore[assignment]
        if self.fs.exists(self.layout.failure_final):
            final_raw = self.fs.read(self.layout.failure_final, 0o644)
            final_candidates = tuple(candidate for candidate in possible_failures if candidate == final_raw)
            if len(final_candidates) != 1:
                raise BindingPublisherError("failure final topology bytes differ")
            matching_candidates = final_candidates
            parsed = parse_canonical(final_raw)
            validate_failure(parsed, self.identity)
            failure_value = parsed  # type: ignore[assignment]
            if pending_raw is not None and pending_raw != final_raw:
                raise BindingPublisherError("failure pending and final topology differ")
        state900_path = self.layout.state_pending("900")
        if self.fs.exists(state900_path):
            if final_raw is None or failure_value is None:
                raise BindingPublisherError("state 900 pending lacks final failure receipt")
            previous = states[-1]
            expected = self._state_raw("900", {
                "failure_receipt_bytes": len(final_raw),
                "failure_receipt_sha256": sha256(final_raw),
            }, (previous[0], previous[1]), failure_value)
            self._optional_prefix(state900_path, expected, 0o600, "state 900")
        return matching_candidates

    def _validate_nonterminal_topology(
        self, states: Sequence[tuple[str, bytes, dict[str, object]]],
    ) -> tuple[bytes, ...]:
        highest = states[-1][0]
        if highest not in {"000", "010", "020", "030"}:
            raise BindingPublisherError("nonterminal ordinal differs")
        committed = {item[0]: item[1] for item in states}
        next_state = self._next_success_state_raw(states)
        for ordinal in STATE_NAMES:
            pending_path = self.layout.state_pending(ordinal)
            if ordinal in committed:
                self._optional_prefix(pending_path, committed[ordinal], 0o600, f"state {ordinal}")
            elif next_state is not None and pending_path == next_state[0]:
                self._optional_prefix(pending_path, next_state[1], 0o600, f"state {ordinal}")
            elif ordinal == "900":
                continue
            elif self.fs.exists(pending_path):
                raise BindingPublisherError("future state pending artifact")
        self._require_final_absent(self.layout.receipt_final) if highest in {"000", "010", "020"} else None
        failure_candidates: tuple[bytes, ...] = ()
        if self.fs.exists(self.layout.failure_final) or self.fs.exists(self.layout.failure_pending) or self.fs.exists(self.layout.state_pending("900")):
            failure_candidates = self._validate_failure_residue(states)
        if highest == "000":
            binding_pending = self._optional_prefix(self.layout.binding_pending, BINDING_BYTES, 0o600, "binding")
            self._require_final_absent(self.layout.binding_final)
            self._require_final_absent(self.layout.receipt_pending)
            if next_state is not None and self.fs.exists(next_state[0]) and binding_pending != BINDING_BYTES:
                raise BindingPublisherError("state 010 pending lacks complete binding pending")
        elif highest == "010":
            binding_pending = self._optional_exact(self.layout.binding_pending, BINDING_BYTES, 0o600, "binding")
            binding_final = self._optional_exact(self.layout.binding_final, BINDING_BYTES, 0o600, "binding final")
            if binding_pending is None and binding_final is None:
                raise BindingPublisherError("state 010 lacks binding artifact")
            self._require_final_absent(self.layout.receipt_pending)
            if next_state is not None and self.fs.exists(next_state[0]) and binding_final is None:
                raise BindingPublisherError("state 020 pending lacks final binding")
        elif highest == "020":
            self._require_final_absent(self.layout.binding_pending)
            self._optional_exact(self.layout.binding_final, BINDING_BYTES, 0o600, "binding final")
            if not self.fs.exists(self.layout.binding_final):
                raise BindingPublisherError("state 020 lacks final binding")
            receipt = canonical_json(success_receipt(self.identity))
            receipt_pending = self._optional_prefix(self.layout.receipt_pending, receipt, 0o644, "receipt")
            if next_state is not None and self.fs.exists(next_state[0]) and receipt_pending != receipt:
                raise BindingPublisherError("state 030 pending lacks complete receipt pending")
        else:
            self._require_final_absent(self.layout.binding_pending)
            self._optional_exact(self.layout.binding_final, BINDING_BYTES, 0o600, "binding final")
            receipt = canonical_json(success_receipt(self.identity))
            receipt_pending = self._optional_exact(self.layout.receipt_pending, receipt, 0o644, "receipt")
            receipt_final = self._optional_exact(self.layout.receipt_final, receipt, 0o644, "receipt final")
            if receipt_final is not None and (
                self.fs.exists(self.layout.failure_pending)
                or self.fs.exists(self.layout.failure_final)
                or self.fs.exists(self.layout.state_pending("900"))
            ):
                raise BindingPublisherError("failure residue follows promoted success receipt")
            if receipt_pending is None and receipt_final is None:
                raise BindingPublisherError("state 030 lacks receipt artifact")
            if next_state is not None and self.fs.exists(next_state[0]) and receipt_final is None:
                raise BindingPublisherError("state 040 pending lacks final receipt")
        return failure_candidates

    def _next_success_state_raw(self, states: Sequence[tuple[str, bytes, dict[str, object]]]) -> tuple[Path, bytes] | None:
        highest, previous_raw, previous_value = states[-1]
        if highest == "000":
            raw = self._state_raw("010", {
                "binding_pending_bytes": len(BINDING_BYTES), "binding_pending_sha256": BINDING_SHA256,
            }, (highest, previous_raw))
            return self.layout.state_pending("010"), raw
        if highest == "010":
            raw = self._state_raw("020", {
                "binding_bytes": len(BINDING_BYTES), "binding_sha256": BINDING_SHA256,
            }, (highest, previous_raw))
            return self.layout.state_pending("020"), raw
        if highest == "020":
            receipt = canonical_json(success_receipt(self.identity))
            raw = self._state_raw("030", {
                "public_receipt_pending_bytes": len(receipt), "public_receipt_pending_sha256": sha256(receipt),
            }, (highest, previous_raw), success_receipt(self.identity))
            return self.layout.state_pending("030"), raw
        if highest == "030":
            receipt = canonical_json(previous_value["embedded_public_artifact"])
            raw = self._state_raw("040", {
                "public_receipt_bytes": len(receipt), "public_receipt_sha256": sha256(receipt),
            }, (highest, previous_raw))
            return self.layout.state_pending("040"), raw
        return None

    def _validate_terminal_pending_residue(
        self,
        states: Sequence[tuple[str, bytes, dict[str, object]]],
        failure_state: tuple[str, bytes, dict[str, object]] | None,
    ) -> None:
        expected: dict[Path, tuple[bytes, int]] = {
            self.layout.state_pending(ordinal): (raw, 0o600)
            for ordinal, raw, _value in states
        }
        expected[self.layout.binding_pending] = (BINDING_BYTES, 0o600)
        highest = states[-1][0]
        if highest in {"020", "030", "040"}:
            expected[self.layout.receipt_pending] = (canonical_json(success_receipt(self.identity)), 0o644)
        if failure_state is None:
            if highest != "040":
                raise BindingPublisherError("success terminal state differs")
        else:
            expected[self.layout.state_pending("900")] = (failure_state[1], 0o600)
            failure_raw = canonical_json(failure_state[2]["embedded_public_artifact"])
            expected[self.layout.failure_pending] = (failure_raw, 0o644)
            next_state = self._next_success_state_raw(states)
            if next_state is not None:
                expected[next_state[0]] = (next_state[1], 0o600)
        pending_paths = tuple(self.layout.state_pending(item) for item in STATE_NAMES) + (
            self.layout.binding_pending, self.layout.receipt_pending, self.layout.failure_pending,
        )
        for path in pending_paths:
            if not self.fs.exists(path):
                continue
            contract = expected.get(path)
            if contract is None:
                raise BindingPublisherError("unexpected terminal pending residue")
            expected_raw, mode = contract
            observed = self.fs.read(path, mode)
            if not expected_raw.startswith(observed):
                raise BindingPublisherError("terminal pending residue differs")

    def _require_final_absent(self, path: Path) -> None:
        if self.fs.exists(path):
            raise BindingPublisherError("unexpected terminal final artifact")

    def _validate_terminal_finals(
        self,
        states: Sequence[tuple[str, bytes, dict[str, object]]],
        failure_state: tuple[str, bytes, dict[str, object]] | None,
    ) -> None:
        highest = states[-1][0]
        expected_success_ordinals = SUCCESS_ORDINALS[: SUCCESS_ORDINALS.index(highest) + 1]
        if tuple(item[0] for item in states) != expected_success_ordinals:
            raise BindingPublisherError("terminal predecessor state family differs")
        for ordinal, expected_raw, _value in states:
            if self.fs.read(self.layout.state_final(ordinal), 0o600) != expected_raw:
                raise BindingPublisherError("terminal state final differs")
        for ordinal in SUCCESS_ORDINALS[len(states):]:
            self._require_final_absent(self.layout.state_final(ordinal))
        if failure_state is None:
            if highest != "040":
                raise BindingPublisherError("success terminal predecessor differs")
            self._require_final_absent(self.layout.state_final("900"))
            if self.fs.read(self.layout.binding_final, 0o600) != BINDING_BYTES:
                raise BindingPublisherError("success binding final differs")
            success_raw = canonical_json(success_receipt(self.identity))
            if self.fs.read(self.layout.receipt_final, 0o644) != success_raw:
                raise BindingPublisherError("success receipt final differs")
            self._require_final_absent(self.layout.failure_final)
            return
        if highest not in {"000", "010", "020", "030"}:
            raise BindingPublisherError("failure terminal predecessor differs")
        failure_raw = canonical_json(failure_state[2]["embedded_public_artifact"])
        if self.fs.read(self.layout.state_final("900"), 0o600) != failure_state[1]:
            raise BindingPublisherError("failure state final differs")
        if self.fs.read(self.layout.failure_final, 0o644) != failure_raw:
            raise BindingPublisherError("failure receipt final differs")
        self._require_final_absent(self.layout.receipt_final)
        if highest in {"020", "030"}:
            if self.fs.read(self.layout.binding_final, 0o600) != BINDING_BYTES:
                raise BindingPublisherError("failure binding final differs")
        else:
            self._require_final_absent(self.layout.binding_final)

    def _recover_interrupted_failure(
        self,
        states: Sequence[tuple[str, bytes, dict[str, object]]],
        matching_candidates: Sequence[bytes],
    ) -> str:
        pending = self.fs.read(self.layout.failure_pending, 0o644) if self.fs.exists(self.layout.failure_pending) else None
        final = self.fs.read(self.layout.failure_final, 0o644) if self.fs.exists(self.layout.failure_final) else None
        raw = final if final is not None else pending
        if raw is None or (pending is not None and final is not None and pending != final):
            raise BindingPublisherError("interrupted failure receipt conflict")
        if raw == b"":
            value = failure_receipt(self.identity, "PUBLICATION_FAILURE", "RECOVERY")
            raw = canonical_json(value)
            self.fs.ensure_pending(self.layout.failure_pending, raw, 0o644, "failure")
        else:
            if final is None and pending is not None and pending not in matching_candidates:
                if len(matching_candidates) != 1:
                    raise BindingPublisherError("failure pending bytes conflict: prefix is unreconstructible")
                raw = matching_candidates[0]
                self.fs.ensure_pending(self.layout.failure_pending, raw, 0o644, "failure")
            value = parse_canonical(raw)
            validate_failure(value, self.identity)
        if final is None:
            self.fs.promote(self.layout.failure_pending, self.layout.failure_final, raw, 0o644, "failure")
        elif pending is not None:
            self.fs.promote(self.layout.failure_pending, self.layout.failure_final, raw, 0o644, "failure")
        previous = states[-1]
        state900 = self._state_raw("900", {
            "failure_receipt_bytes": len(raw), "failure_receipt_sha256": sha256(raw),
        }, (previous[0], previous[1]), value)
        self._publish_state("900", state900)
        return "PUBLIC_FAILED"

    def publish_failure(self, faults: Sequence[tuple[str, str]]) -> str:
        self._bind_governed_parents()
        states = self._read_states()
        if not states or states[-1][0] in {"040"} or self.fs.exists(self.layout.state_final("900")):
            raise BindingPublisherError("failure transition differs")
        self._validate_nonterminal_topology(states)
        error_class, stage = select_failure(faults)
        receipt_value = failure_receipt(self.identity, error_class, stage)
        receipt = canonical_json(receipt_value)
        self.fs.ensure_pending(self.layout.failure_pending, receipt, 0o644, "failure")
        self.fs.promote(self.layout.failure_pending, self.layout.failure_final, receipt, 0o644, "failure")
        previous = states[-1]
        state900 = self._state_raw("900", {
            "failure_receipt_bytes": len(receipt), "failure_receipt_sha256": sha256(receipt),
        }, (previous[0], previous[1]), receipt_value)
        self._publish_state("900", state900)
        return "PUBLIC_FAILED"


def production_main_guard() -> None:
    """Reject before any filesystem operation until a reviewed successor activates it."""
    if (
        PUBLICATION_ACTIVATION_SHA256 is None
        or PUBLICATION_ACCEPTANCE_PATH is None
        or PUBLICATION_ACCEPTANCE_SHA256 is None
    ):
        raise BindingPublisherError("PMO1 Phase B binding publication is not authorized")
    raise BindingPublisherError("reviewed activation successor is not implemented")


__all__ = [
    "AUTHORITY", "BINDING_BYTES", "BINDING_IMPLEMENTATION_HASHES", "BINDING_SHA256",
    "BindingPublisher", "BindingPublisherError", "CREATED_AT_UTC", "DescriptorFS",
    "ERROR_CLASSES", "PRODUCTION_LAYOUT", "PUBLICATION_ACCEPTANCE_PATH",
    "PUBLICATION_ACCEPTANCE_SHA256", "PUBLICATION_ACTIVATION_SHA256",
    "PUBLISHER_IMPLEMENTATION_PATHS", "PublicationFault", "PublicationIdentity",
    "PublicationLayout", "RUNTIME_PROVENANCE_HASHES", "STAGES", "STATE_IDENTIFIERS", "canonical_json",
    "failure_receipt", "parse_canonical", "production_main_guard", "publication_attempt_id",
    "select_failure", "sha256", "state_value", "success_receipt", "validate_acceptance",
    "validate_binding_implementation_bytes", "validate_failure", "validate_file_bindings",
    "validate_publication_request", "validate_publisher_hashes",
    "validate_publisher_implementation_bytes", "validate_runtime_provenance", "validate_state",
    "validate_success",
]
