"""Descriptor-bound identity check for two authenticated Python executables."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
import re
import selectors
import stat
import subprocess
import time
from typing import Any


WORKSPACE_ROOT = "${PROJECT_ROOT}"
RUN_ID = "pilot-project_owner-runtime-identity-v9-001"
NONCE = "eefc0954f1ac6c8f6abcd35b6d68d1f621b5b363758ce84da205b3cc4900b286"
MODE = "fixed_descriptor_bound_runtime_identity"
OUTPUT_CHILD = "authenticated-python-runtime-identity-v9"
PRIVATE_RESULT_LEAF = "runtime-identities.json"
TERMINAL_LEAF = "terminal-receipt.json"
PUBLIC_RESULT_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-result-2026-08-10.json"
TARGET_IMPLEMENTATION = "cpython"
TARGET_VERSION = "3.13.12"
TIMEOUT_SECONDS = 3.0
STREAM_LIMIT = 128
MAX_BINDING_BYTES = 1024 * 1024
MAX_ARTIFACT_BYTES = 1024 * 1024
FIXED_SUFFIX = (
    "-I",
    "-S",
    "-E",
    "-c",
    "import sys;print('%s|%d.%d.%d'%(sys.implementation.name,*sys.version_info[:3]))",
)
CANDIDATES = (
    ("/usr/bin/python3", "a961f78075d8e7621ef4f5d764c64ef8a41bf66c0a98ab5cb6ca39b85ce31c93", 118880),
    ("/opt/homebrew/opt/python@3.12/Frameworks/Python.framework/Versions/3.12/bin/python3.12", "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805", 52448),
)
OUTPUT_PATTERN = re.compile(rb"^(cpython|pypy)\|([0-9]+)\.([0-9]+)\.([0-9]+)\n$")

REQUEST_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-owner-decision-request-2026-08-10.json"
REQUEST_SHA256 = "d4a6d92ece4e6c4501d2383bc38900ead4044f3b7fa2ef19d33ef2139e4680bb"
REQUEST_REVIEW_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-owner-decision-request-independent-review-2026-08-10.json"
REQUEST_REVIEW_SHA256 = "a2d4dfd2beb7e94d35788707370940f84b0f0dd206468edde9bb6537bf16d6fc"
ACCEPTANCE_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-owner-acceptance-2026-08-10.json"
ACCEPTANCE_SHA256 = "278ec8b02211966a9565947ab2fa34129d11bedb5282d044b43eab89546c65e3"
V7_INVENTORY_PATH = "docs/fund/private/authenticated-python-runtime-candidates-v7/runtime-candidate-inventory.json"
V7_INVENTORY_SHA256 = "97e6d17b7f9c25f527c7c327850aac56d3a0487413ad993adfdba63873394b24"
V7_REVIEW_PATH = "docs/fund/fund-authenticated-python-runtime-candidate-inventory-v7-result-independent-review-2026-08-10.json"
V7_REVIEW_SHA256 = "2fd3361d19ffc0a881e45c04395d7499c2f87c1a7529159c839177460a7f24bb"
V8_REQUEST_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v8-owner-decision-request-2026-08-10.json"
V8_REQUEST_SHA256 = "898f829ceca8c6f2508ca44e9e57607b7701263c7058a10d38797061adda106a"
SCRIPT_PATH = "services/api/scripts/identify_authenticated_python_runtime_candidates_v9.py"
TEST_PATH = "services/api/tests/test_authenticated_python_runtime_identity_v9.py"
TEST_SHA256 = "447b3062faa15dc17febf715e7144eef597da884a0881116f86d905794a01b8f"
IMPLEMENTATION_REVIEW_PATH = "docs/fund/fund-authenticated-python-runtime-identity-v9-implementation-independent-review-2026-08-10.json"

STATIC_BINDINGS = {
    REQUEST_PATH: REQUEST_SHA256,
    REQUEST_REVIEW_PATH: REQUEST_REVIEW_SHA256,
    ACCEPTANCE_PATH: ACCEPTANCE_SHA256,
    V7_INVENTORY_PATH: V7_INVENTORY_SHA256,
    V7_REVIEW_PATH: V7_REVIEW_SHA256,
    V8_REQUEST_PATH: V8_REQUEST_SHA256,
    TEST_PATH: TEST_SHA256,
}


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


class IdentityV9Error(Exception):
    code = "IDENTITY_V9_ERROR"

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}")


class GovernanceError(IdentityV9Error):
    code = "GOVERNANCE_INVALID"


class IdentityError(IdentityV9Error):
    code = "IDENTITY_INVALID"


class PublicationError(IdentityV9Error):
    code = "PUBLICATION_FAILED"


class AuthorityExhausted(IdentityV9Error):
    code = "AUTHORITY_EXHAUSTED"


def _identity(value: Any) -> tuple[int, int, int, int, int, int]:
    return (value.st_mode, value.st_size, value.st_dev, value.st_ino, value.st_mtime_ns, value.st_ctime_ns)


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
            raw = _read_exact(descriptor, opened.st_size, MAX_BINDING_BYTES)
            if _identity(os.fstat(descriptor)) != _identity(opened) or _identity(os.lstat(path)) != _identity(opened):
                raise GovernanceError(f"binding changed while reading: {path}")
        finally:
            os.close(descriptor)
        if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise GovernanceError(f"binding hash differs: {path}")
        return raw


def _read_exact(descriptor: int, expected_size: int, limit: int) -> bytes:
    if expected_size < 0 or expected_size > limit:
        raise IdentityError("read size exceeds limit")
    chunks = []
    count = 0
    while count < expected_size:
        raw = os.read(descriptor, min(65536, expected_size - count))
        if not raw:
            break
        chunks.append(raw)
        count += len(raw)
    if count != expected_size:
        raise IdentityError("short bounded read")
    return b"".join(chunks)


@dataclass(frozen=True)
class VerifiedCandidate:
    path: str
    sha256: str
    size: int
    descriptor: int
    identity: Any

    @classmethod
    def open(cls, candidate: tuple[str, str, int]) -> "VerifiedCandidate":
        if candidate not in CANDIDATES:
            raise IdentityError("candidate is not compiled")
        path, expected_hash, expected_size = candidate
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode) or before.st_size != expected_size:
            raise IdentityError("candidate type or size differs")
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            opened = os.fstat(descriptor)
            if _identity(opened) != _identity(before):
                raise IdentityError("candidate identity changed before hash")
            raw = _read_exact(descriptor, expected_size, expected_size)
            if hashlib.sha256(raw).hexdigest() != expected_hash:
                raise IdentityError("candidate hash differs")
            if _identity(os.fstat(descriptor)) != _identity(opened) or _identity(os.lstat(path)) != _identity(opened):
                raise IdentityError("candidate identity changed while hashing")
            os.lseek(descriptor, 0, os.SEEK_SET)
            return cls(path, expected_hash, expected_size, descriptor, opened)
        except BaseException:
            os.close(descriptor)
            raise


def _parse_output(stdout: bytes, stderr: bytes, returncode: int) -> dict[str, Any]:
    if type(stdout) is not bytes or type(stderr) is not bytes or type(returncode) is not int:
        raise IdentityError("process result types differ")
    if returncode != 0 or stderr != b"" or len(stdout) > STREAM_LIMIT:
        raise IdentityError("process exit stderr or stdout limit differs")
    match = OUTPUT_PATTERN.fullmatch(stdout)
    if match is None:
        raise IdentityError("stdout grammar differs")
    implementation = match.group(1).decode("ascii")
    version = ".".join(group.decode("ascii") for group in match.groups()[1:])
    return {
        "compatible": implementation == TARGET_IMPLEMENTATION and version == TARGET_VERSION,
        "implementation": implementation,
        "version": version,
    }


class DescriptorExecutor:
    @staticmethod
    def _stop(process: subprocess.Popen[bytes]) -> None:
        kill_failure: BaseException | None = None
        try:
            process.kill()
        except BaseException as exc:
            kill_failure = exc
        try:
            process.wait(timeout=1)
        except BaseException as wait_failure:
            raise IdentityError(
                f"process termination unproven;kill={type(kill_failure).__name__ if kill_failure else 'none'};"
                f"wait={type(wait_failure).__name__}"
            ) from wait_failure

    def _bounded_collect(self, process: subprocess.Popen[bytes]) -> tuple[bytes, bytes, int]:
        if process.stdout is None or process.stderr is None:
            raise IdentityError("process pipes absent")
        selector = selectors.DefaultSelector()
        buffers = {"stdout": bytearray(), "stderr": bytearray()}
        try:
            for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, name)
            deadline = time.monotonic() + TIMEOUT_SECONDS
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise IdentityError("identity process timed out")
                events = selector.select(remaining)
                if not events:
                    raise IdentityError("identity process timed out")
                for key, _ in events:
                    raw = os.read(key.fileobj.fileno(), STREAM_LIMIT + 1 - len(buffers[key.data]))
                    if not raw:
                        selector.unregister(key.fileobj)
                        continue
                    buffers[key.data].extend(raw)
                    if len(buffers[key.data]) > STREAM_LIMIT:
                        raise IdentityError(f"{key.data} exceeds limit")
            remaining = max(0.0, deadline - time.monotonic())
            return bytes(buffers["stdout"]), bytes(buffers["stderr"]), process.wait(timeout=remaining)
        except BaseException as primary:
            try:
                self._stop(process)
            except BaseException as cleanup:
                raise IdentityError(
                    f"process failure with cleanup failure;primary={type(primary).__name__};"
                    f"cleanup={type(cleanup).__name__}"
                ) from primary
            raise
        finally:
            selector.close()
            process.stdout.close()
            process.stderr.close()

    def execute(self, opened: VerifiedCandidate) -> dict[str, Any]:
        compiled = (opened.path, opened.sha256, opened.size)
        if compiled not in CANDIDATES or _identity(os.fstat(opened.descriptor)) != _identity(opened.identity):
            raise IdentityError("verified descriptor binding differs")
        descriptor_path = f"/dev/fd/{opened.descriptor}"
        process = subprocess.Popen(
            (descriptor_path, *FIXED_SUFFIX),
            executable=descriptor_path,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={},
            close_fds=True,
            pass_fds=(opened.descriptor,),
        )
        try:
            stdout, stderr, returncode = self._bounded_collect(process)
        except BaseException as primary:
            try:
                self._check_post_identity(opened)
            except BaseException as post_failure:
                raise IdentityError(
                    f"execution and post-identity failures;primary={type(primary).__name__};"
                    f"post={type(post_failure).__name__}"
                ) from primary
            raise
        self._check_post_identity(opened)
        result = _parse_output(stdout, stderr, returncode)
        return {"candidate_path": opened.path, "sha256": opened.sha256, "size": opened.size, **result}

    @staticmethod
    def _check_post_identity(opened: VerifiedCandidate) -> None:
        if _identity(os.fstat(opened.descriptor)) != _identity(opened.identity) or _identity(os.lstat(opened.path)) != _identity(opened.identity):
            raise IdentityError("candidate identity changed during execution")


class RuntimeIdentifier:
    def identify_all(self) -> list[dict[str, Any]]:
        results = []
        for candidate in CANDIDATES:
            opened = VerifiedCandidate.open(candidate)
            try:
                results.append(DescriptorExecutor().execute(opened))
            finally:
                os.close(opened.descriptor)
        return results


@dataclass
class OwnedRoot:
    descriptor: int


def _validate_directory(descriptor: int) -> None:
    value = os.fstat(descriptor)
    if not stat.S_ISDIR(value.st_mode) or value.st_uid != os.geteuid() or value.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise PublicationError("directory is not owner controlled")


class OutputProvisioner:
    def provision(self) -> OwnedRoot:
        descriptors = []
        try:
            current = os.open(WORKSPACE_ROOT, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
            descriptors.append(current)
            _validate_directory(current)
            for leaf in ("docs", "fund", "private"):
                current = os.open(leaf, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
                descriptors.append(current)
                _validate_directory(current)
            try:
                child = os.open(OUTPUT_CHILD, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
            except FileNotFoundError:
                os.mkdir(OUTPUT_CHILD, 0o700, dir_fd=current)
                os.fsync(current)
                child = os.open(OUTPUT_CHILD, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
            descriptors.append(child)
            _validate_directory(child)
            descriptors.pop()
            return OwnedRoot(child)
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)


class PrivatePublisher:
    def __init__(self, root: OwnedRoot):
        self.root = root

    def _new(self, leaf: str, raw: bytes) -> None:
        if not leaf or "/" in leaf or "\\" in leaf or len(raw) > MAX_ARTIFACT_BYTES:
            raise PublicationError("invalid private artifact")
        descriptor = os.open(leaf, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=self.root.descriptor)
        try:
            offset = 0
            while offset < len(raw):
                written = os.write(descriptor, raw[offset:])
                if written <= 0:
                    raise PublicationError("short private write")
                offset += written
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.fsync(self.root.descriptor)

    def create_authority(self, raw: bytes) -> bool:
        try:
            self._new(f"authority-{hashlib.sha256(RUN_ID.encode()).hexdigest()}.json", raw)
            return True
        except FileExistsError:
            return False

    def publish(self, leaf: str, raw: bytes) -> None:
        stage = f".{leaf}.stage"
        try:
            self._new(stage, raw)
            os.link(stage, leaf, src_dir_fd=self.root.descriptor, dst_dir_fd=self.root.descriptor, follow_symlinks=False)
            os.unlink(stage, dir_fd=self.root.descriptor)
            os.fsync(self.root.descriptor)
        except BaseException as exc:
            try:
                os.unlink(stage, dir_fd=self.root.descriptor)
                os.fsync(self.root.descriptor)
            except BaseException:
                pass
            if isinstance(exc, IdentityV9Error):
                raise
            raise PublicationError(type(exc).__name__) from exc


class PublicPublisher:
    def publish(self, raw: bytes) -> None:
        descriptors = []
        stage_created = False
        publication_directory = None
        stage = ".fund-authenticated-python-runtime-identity-v9-result.stage"
        destination = os.path.basename(PUBLIC_RESULT_PATH)
        try:
            current = os.open(WORKSPACE_ROOT, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
            descriptors.append(current)
            _validate_directory(current)
            for leaf in ("docs", "fund"):
                current = os.open(leaf, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
                descriptors.append(current)
                _validate_directory(current)
            publication_directory = current
            descriptor = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=current)
            stage_created = True
            try:
                offset = 0
                while offset < len(raw):
                    written = os.write(descriptor, raw[offset:])
                    if written <= 0:
                        raise PublicationError("short public write")
                    offset += written
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.link(stage, destination, src_dir_fd=current, dst_dir_fd=current, follow_symlinks=False)
            os.unlink(stage, dir_fd=current)
            stage_created = False
            os.fsync(current)
        except BaseException as exc:
            if publication_directory is not None and stage_created:
                try:
                    os.unlink(stage, dir_fd=publication_directory)
                    os.fsync(publication_directory)
                except BaseException:
                    pass
            if isinstance(exc, IdentityV9Error):
                raise
            raise PublicationError(type(exc).__name__) from exc
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)


def _current_source_sha256() -> str:
    return hashlib.sha256(ExactBindingReader().read(SCRIPT_PATH)).hexdigest()


def _validate_review(raw: bytes, source_hash: str) -> None:
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GovernanceError("implementation review JSON differs") from exc
    if not all((
        value.get("verdict") == "pass",
        value.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        value.get("owner_acceptance") == {"path": ACCEPTANCE_PATH, "sha256": ACCEPTANCE_SHA256},
        value.get("reviewed_files") == {SCRIPT_PATH: source_hash, TEST_PATH: TEST_SHA256},
    )):
        raise GovernanceError("implementation review does not bind clean files")


def run_once() -> dict[str, Any]:
    governance = ExactBindingReader()
    for path, expected in STATIC_BINDINGS.items():
        governance.read(path, expected)
    source_hash = _current_source_sha256()
    _validate_review(governance.read(IMPLEMENTATION_REVIEW_PATH), source_hash)
    root = OutputProvisioner().provision()
    try:
        private = PrivatePublisher(root)
        authority = canonical_bytes({"artifact": "fund_authenticated_python_runtime_identity_v9_authority", "mode": MODE, "nonce_sha256": hashlib.sha256(NONCE.encode()).hexdigest(), "run_id": RUN_ID, "status": "CONSUMED"})
        try:
            if not private.create_authority(authority):
                raise AuthorityExhausted("v9 authority consumed")
        except AuthorityExhausted:
            raise
        except BaseException as original:
            error = {"code": original.code if isinstance(original, IdentityV9Error) else "UNEXPECTED_TYPED_FAILURE", "detail": original.detail if isinstance(original, IdentityV9Error) else type(original).__name__}
            try:
                private.publish(TERMINAL_LEAF, canonical_bytes({"artifact": "fund_authenticated_python_runtime_identity_v9_terminal_receipt", "error": error, "private_result_sha256": None, "public_result_sha256": None, "run_id": RUN_ID, "status": "FAILED_AUTHORITY_POSSIBLY_CONSUMED"}))
            except BaseException:
                pass
            raise
        try:
            identities = RuntimeIdentifier().identify_all()
            private_value = {"artifact": "fund_authenticated_python_runtime_identity_v9_private", "identities": identities, "run_id": RUN_ID, "status": "COMPLETE"}
            private_raw = canonical_bytes(private_value)
            private.publish(PRIVATE_RESULT_LEAF, private_raw)
            compatible_count = sum(value["compatible"] for value in identities)
            public = {"artifact": "fund_authenticated_python_runtime_identity_v9_result", "candidate_count": len(identities), "compatible_count": compatible_count, "private_result_sha256": hashlib.sha256(private_raw).hexdigest(), "run_id": RUN_ID, "status": "PUBLISHED_PENDING_TERMINAL"}
            public_raw = canonical_bytes(public)
            PublicPublisher().publish(public_raw)
            terminal = {"artifact": "fund_authenticated_python_runtime_identity_v9_terminal_receipt", "error": None, "private_result_sha256": hashlib.sha256(private_raw).hexdigest(), "public_result_sha256": hashlib.sha256(public_raw).hexdigest(), "run_id": RUN_ID, "status": "COMPLETE"}
            private.publish(TERMINAL_LEAF, canonical_bytes(terminal))
            return public
        except BaseException as original:
            error = {"code": original.code if isinstance(original, IdentityV9Error) else "UNEXPECTED_TYPED_FAILURE", "detail": original.detail if isinstance(original, IdentityV9Error) else type(original).__name__}
            try:
                private.publish(TERMINAL_LEAF, canonical_bytes({"artifact": "fund_authenticated_python_runtime_identity_v9_terminal_receipt", "error": error, "private_result_sha256": None, "public_result_sha256": None, "run_id": RUN_ID, "status": "FAILED"}))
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
