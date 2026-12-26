"""One-shot, non-executing inventory of eight exact Python runtime candidates."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
import stat
from typing import Any


WORKSPACE_ROOT = "${PROJECT_ROOT}"
RUN_ID = "pilot-project_owner-runtime-candidates-v7-001"
NONCE = "7cad4c0c0d3d8253b31767a2aa5fd27b0aa4937b8ddd15ae0bcc7209b53796a3"
MODE = "read_only_candidate_inventory"
OUTPUT_ROOT = "docs/fund/private/authenticated-python-runtime-candidates-v7"
PRIVATE_INVENTORY_LEAF = "runtime-candidate-inventory.json"
TERMINAL_RECEIPT_LEAF = "terminal-receipt.json"
PUBLIC_RESULT_PATH = "docs/fund/fund-authenticated-python-runtime-candidate-inventory-v7-result-2026-08-10.json"
MAX_HASH_BYTES = 64 * 1024 * 1024
MAX_BINDING_BYTES = 1024 * 1024
MAX_ARTIFACT_BYTES = 1024 * 1024
MAX_SYMLINK_HOPS = 4

CANDIDATE_PATHS = (
    "/opt/homebrew/bin/python3.13",
    "/opt/homebrew/opt/python@3.13/bin/python3.13",
    "/opt/homebrew/bin/python3",
    "/usr/local/bin/python3.13",
    "/usr/local/bin/python3",
    "/usr/bin/python3",
    "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13",
    "${PROJECT_ROOT}/services/api/.venv/bin/python",
)
ALLOWED_ROOTS = (
    "/opt/homebrew",
    "/usr/local",
    "/usr/bin",
    "/Library/Frameworks/Python.framework",
    "${PROJECT_ROOT}/services/api/.venv",
)

REQUEST_PATH = "docs/fund/fund-authenticated-python-runtime-candidate-inventory-v7-owner-decision-request-2026-08-10.json"
REQUEST_SHA256 = "8b47d59c108b9134cf8aaef7cc589addc4bafc61a169330ad01a937f3eb52c46"
REQUEST_REVIEW_PATH = "docs/fund/fund-authenticated-python-runtime-candidate-inventory-v7-owner-decision-request-independent-review-2026-08-10.json"
REQUEST_REVIEW_SHA256 = "405d3a00e719fe71ef29e00da8e7c10036385bebbaa49790f4dcbd5e3dc596ce"
ACCEPTANCE_PATH = "docs/fund/fund-authenticated-python-runtime-candidate-inventory-v7-owner-acceptance-2026-08-10.json"
ACCEPTANCE_SHA256 = "c5727188d327b2330f63840ea86cd2e2bb6cf126536a772a88bbd20ad5cc3dd9"
V6_RESULT_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v6-result-2026-08-10.json"
V6_RESULT_SHA256 = "794d4289b0a99d0d869f5ccebe24c6474cc1d3783f2181d7a4d55d61b46fb9f9"
V6_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v6-result-independent-review-2026-08-10.json"
V6_REVIEW_SHA256 = "8c834b73cdc92e4c9144c16a1641c004213c960fadfa689b39b5ad72573a1956"
SCRIPT_PATH = "services/api/scripts/inventory_authenticated_python_runtime_candidates_v7.py"
TEST_PATH = "services/api/tests/test_authenticated_python_runtime_candidate_inventory_v7.py"
TEST_SHA256 = "592382d151ca9db8bc19d003df7b44851be6a07f147de9752dda688632ef125e"
IMPLEMENTATION_REVIEW_PATH = "docs/fund/fund-authenticated-python-runtime-candidate-inventory-v7-implementation-independent-review-2026-08-10.json"

STATIC_BINDINGS = {
    REQUEST_PATH: REQUEST_SHA256,
    REQUEST_REVIEW_PATH: REQUEST_REVIEW_SHA256,
    ACCEPTANCE_PATH: ACCEPTANCE_SHA256,
    V6_RESULT_PATH: V6_RESULT_SHA256,
    V6_REVIEW_PATH: V6_REVIEW_SHA256,
    TEST_PATH: TEST_SHA256,
}


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


class InventoryError(Exception):
    code = "INVENTORY_ERROR"

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}")


class GovernanceError(InventoryError):
    code = "GOVERNANCE_INVALID"


class CandidateRejected(InventoryError):
    code = "CANDIDATE_REJECTED"


class AuthorityExhausted(InventoryError):
    code = "AUTHORITY_EXHAUSTED"


class PublicationError(InventoryError):
    code = "PUBLICATION_FAILED"


def _identity(value: Any) -> tuple[int, int, int, int, int, int]:
    return (
        value.st_mode,
        value.st_size,
        value.st_dev,
        value.st_ino,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


class ExactBindingReader:
    def read(self, path: str, expected_sha256: str | None = None) -> bytes:
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_BINDING_BYTES:
            raise GovernanceError(f"untrusted binding: {path}")
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            opened = os.fstat(descriptor)
            if _identity(opened) != _identity(before):
                raise GovernanceError(f"binding identity changed: {path}")
            chunks = []
            count = 0
            while count < opened.st_size:
                raw = os.read(descriptor, min(65536, opened.st_size - count))
                if not raw:
                    break
                chunks.append(raw)
                count += len(raw)
            if count != opened.st_size or _identity(os.fstat(descriptor)) != _identity(opened) or _identity(os.lstat(path)) != _identity(opened):
                raise GovernanceError(f"binding changed while reading: {path}")
            result = b"".join(chunks)
        finally:
            os.close(descriptor)
        if expected_sha256 is not None and hashlib.sha256(result).hexdigest() != expected_sha256:
            raise GovernanceError(f"binding hash differs: {path}")
        return result


@dataclass
class OwnedRoot:
    descriptor: int


def _validate_owned_directory(descriptor: int, label: str) -> None:
    details = os.fstat(descriptor)
    if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.geteuid() or details.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise PublicationError(f"untrusted directory: {label}")


class OutputProvisioner:
    def provision(self) -> OwnedRoot:
        descriptors = []
        try:
            current = os.open(WORKSPACE_ROOT, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
            descriptors.append(current)
            _validate_owned_directory(current, "workspace")
            for leaf in ("docs", "fund", "private"):
                current = os.open(leaf, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
                descriptors.append(current)
                _validate_owned_directory(current, leaf)
            try:
                child = os.open("authenticated-python-runtime-candidates-v7", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
            except FileNotFoundError:
                os.mkdir("authenticated-python-runtime-candidates-v7", 0o700, dir_fd=current)
                os.fsync(current)
                child = os.open("authenticated-python-runtime-candidates-v7", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
            descriptors.append(child)
            _validate_owned_directory(child, "v7 output root")
            descriptors.pop()
            return OwnedRoot(child)
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)


class PrivateDurablePublisher:
    def __init__(self, root: OwnedRoot):
        self.root = root

    def _write_new(self, leaf: str, raw: bytes) -> None:
        if "/" in leaf or "\\" in leaf or not leaf or len(raw) > MAX_ARTIFACT_BYTES:
            raise PublicationError("invalid private artifact")
        descriptor = os.open(leaf, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=self.root.descriptor)
        try:
            offset = 0
            while offset < len(raw):
                written = os.write(descriptor, raw[offset:])
                if written <= 0:
                    raise PublicationError("short write")
                offset += written
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.fsync(self.root.descriptor)

    def create_authority(self, raw: bytes) -> bool:
        leaf = f"authority-{hashlib.sha256(RUN_ID.encode()).hexdigest()}.json"
        try:
            self._write_new(leaf, raw)
            return True
        except FileExistsError:
            return False

    def publish(self, leaf: str, raw: bytes) -> None:
        stage = f".{leaf}.stage"
        try:
            self._write_new(stage, raw)
            os.link(stage, leaf, src_dir_fd=self.root.descriptor, dst_dir_fd=self.root.descriptor, follow_symlinks=False)
            os.unlink(stage, dir_fd=self.root.descriptor)
            os.fsync(self.root.descriptor)
        except BaseException as exc:
            try:
                os.unlink(stage, dir_fd=self.root.descriptor)
            except BaseException:
                pass
            if isinstance(exc, InventoryError):
                raise
            raise PublicationError(type(exc).__name__) from exc


class PublicResultPublisher:
    def publish(self, raw: bytes) -> None:
        descriptors = []
        stage = ".fund-authenticated-python-runtime-candidate-inventory-v7-result.stage"
        destination = os.path.basename(PUBLIC_RESULT_PATH)
        current: int | None = None
        publication_directory: int | None = None
        file_descriptor: int | None = None
        stage_created = False
        try:
            current = os.open(WORKSPACE_ROOT, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
            descriptors.append(current)
            _validate_owned_directory(current, "workspace")
            for leaf in ("docs", "fund"):
                current = os.open(leaf, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
                descriptors.append(current)
                _validate_owned_directory(current, leaf)
            publication_directory = current
            file_descriptor = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=current)
            stage_created = True
            try:
                offset = 0
                while offset < len(raw):
                    written = os.write(file_descriptor, raw[offset:])
                    if written <= 0:
                        raise PublicationError("short public-result write")
                    offset += written
                os.fsync(file_descriptor)
            finally:
                os.close(file_descriptor)
                file_descriptor = None
            os.link(stage, destination, src_dir_fd=current, dst_dir_fd=current, follow_symlinks=False)
            os.unlink(stage, dir_fd=current)
            stage_created = False
            os.fsync(current)
        except BaseException as exc:
            if file_descriptor is not None:
                try:
                    os.close(file_descriptor)
                except BaseException:
                    pass
            if publication_directory is not None and stage_created:
                try:
                    os.unlink(stage, dir_fd=publication_directory)
                    os.fsync(publication_directory)
                except BaseException:
                    pass
            if isinstance(exc, InventoryError):
                raise
            raise PublicationError(type(exc).__name__) from exc
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)


def _allowed(path: str) -> bool:
    return any(os.path.commonpath((path, root)) == root for root in ALLOWED_ROOTS)


def _resolve_link(current: str, target: str) -> str:
    resolved = os.path.normpath(target if os.path.isabs(target) else os.path.join(os.path.dirname(current), target))
    if not os.path.isabs(resolved) or not _allowed(resolved):
        raise CandidateRejected("symlink target escapes allowed roots")
    return resolved


class CandidateInspector:
    def inspect_one(self, candidate: str) -> dict[str, Any]:
        current = candidate
        chain = []
        seen = set()
        for hop in range(MAX_SYMLINK_HOPS + 1):
            if current in seen:
                raise CandidateRejected("symlink cycle")
            seen.add(current)
            try:
                before = os.lstat(current)
            except FileNotFoundError:
                return {"candidate_path": candidate, "resolved_path": current, "status": "MISSING", "symlink_chain": chain}
            if stat.S_ISLNK(before.st_mode):
                if hop == MAX_SYMLINK_HOPS:
                    raise CandidateRejected("symlink hop limit exceeded")
                target = os.readlink(current)
                if _identity(os.lstat(current)) != _identity(before):
                    raise CandidateRejected("symlink identity changed")
                next_path = _resolve_link(current, target)
                chain.append({"link": current, "target": target, "resolved_target": next_path})
                current = next_path
                continue
            if not stat.S_ISREG(before.st_mode) or not 0 <= before.st_size <= MAX_HASH_BYTES:
                raise CandidateRejected("terminal target is not a bounded regular file")
            descriptor = os.open(current, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
            try:
                opened = os.fstat(descriptor)
                if _identity(opened) != _identity(before):
                    raise CandidateRejected("terminal identity changed before hash")
                digest = hashlib.sha256()
                count = 0
                while count < opened.st_size:
                    raw = os.read(descriptor, min(65536, opened.st_size - count))
                    if not raw:
                        break
                    digest.update(raw)
                    count += len(raw)
                if count != opened.st_size or _identity(os.fstat(descriptor)) != _identity(opened) or _identity(os.lstat(current)) != _identity(opened):
                    raise CandidateRejected("terminal identity changed while hashing")
            finally:
                os.close(descriptor)
            return {"candidate_path": candidate, "resolved_path": current, "sha256": digest.hexdigest(), "size": count, "status": "ELIGIBLE", "symlink_chain": chain}
        raise CandidateRejected("unreachable symlink state")

    def inspect_all(self) -> list[dict[str, Any]]:
        records = []
        for candidate in CANDIDATE_PATHS:
            try:
                records.append(self.inspect_one(candidate))
            except CandidateRejected as exc:
                records.append({"candidate_path": candidate, "reason": exc.detail, "status": "REJECTED"})
        return records


def _current_source_sha256() -> str:
    return hashlib.sha256(ExactBindingReader().read(SCRIPT_PATH)).hexdigest()


def _validate_review(raw: bytes, source_hash: str) -> None:
    try:
        review = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GovernanceError("implementation review is invalid JSON") from exc
    if not all((
        review.get("verdict") == "pass",
        review.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        review.get("owner_acceptance") == {"path": ACCEPTANCE_PATH, "sha256": ACCEPTANCE_SHA256},
        review.get("reviewed_files") == {SCRIPT_PATH: source_hash, TEST_PATH: TEST_SHA256},
    )):
        raise GovernanceError("implementation review does not bind clean exact files")


def _authority_bytes() -> bytes:
    return canonical_bytes({"artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_authority", "mode": MODE, "nonce_sha256": hashlib.sha256(NONCE.encode()).hexdigest(), "run_id": RUN_ID, "status": "CONSUMED"})


def run_once() -> dict[str, Any]:
    governance = ExactBindingReader()
    for path, expected in STATIC_BINDINGS.items():
        governance.read(path, expected)
    source_hash = _current_source_sha256()
    _validate_review(governance.read(IMPLEMENTATION_REVIEW_PATH), source_hash)

    root = OutputProvisioner().provision()
    try:
        private = PrivateDurablePublisher(root)
        try:
            if not private.create_authority(_authority_bytes()):
                raise AuthorityExhausted("v7 inventory authority already consumed")
        except AuthorityExhausted:
            raise
        except BaseException as original:
            error = {"code": original.code if isinstance(original, InventoryError) else "UNEXPECTED_TYPED_FAILURE", "detail": original.detail if isinstance(original, InventoryError) else type(original).__name__}
            try:
                private.publish(TERMINAL_RECEIPT_LEAF, canonical_bytes({"artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_terminal_receipt", "error": error, "inventory_sha256": None, "run_id": RUN_ID, "status": "FAILED_AUTHORITY_POSSIBLY_CONSUMED"}))
            except BaseException:
                pass
            raise
        try:
            records = CandidateInspector().inspect_all()
            inventory = {"artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_private", "mode": MODE, "records": records, "run_id": RUN_ID, "status": "COMPLETE"}
            inventory_raw = canonical_bytes(inventory)
            private.publish(PRIVATE_INVENTORY_LEAF, inventory_raw)
            counts = {name: sum(record["status"] == name for record in records) for name in ("ELIGIBLE", "MISSING", "REJECTED")}
            public = {"artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_result", "eligible_count": counts["ELIGIBLE"], "missing_count": counts["MISSING"], "rejected_count": counts["REJECTED"], "private_inventory_sha256": hashlib.sha256(inventory_raw).hexdigest(), "run_id": RUN_ID, "status": "PUBLISHED_PENDING_TERMINAL"}
            public_raw = canonical_bytes(public)
            PublicResultPublisher().publish(public_raw)
            terminal = {"artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_terminal_receipt", "error": None, "inventory_sha256": hashlib.sha256(inventory_raw).hexdigest(), "public_result_sha256": hashlib.sha256(public_raw).hexdigest(), "run_id": RUN_ID, "status": "COMPLETE"}
            private.publish(TERMINAL_RECEIPT_LEAF, canonical_bytes(terminal))
            return public
        except BaseException as original:
            error = {"code": original.code if isinstance(original, InventoryError) else "UNEXPECTED_TYPED_FAILURE", "detail": original.detail if isinstance(original, InventoryError) else type(original).__name__}
            try:
                private.publish(TERMINAL_RECEIPT_LEAF, canonical_bytes({"artifact": "fund_authenticated_python_runtime_candidate_inventory_v7_terminal_receipt", "error": error, "inventory_sha256": None, "public_result_sha256": None, "run_id": RUN_ID, "status": "FAILED"}))
            except BaseException:
                pass
            raise
    finally:
        os.close(root.descriptor)


def main() -> int:
    run_once()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
