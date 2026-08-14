"""Exact governance activation for one fresh v6 hash-only attempt."""

from __future__ import annotations

import hashlib
import json
import os
import stat

from scripts.run_authenticated_wheel_prerun_inventory_v6 import (
    OsAnchoredProvisioner,
    OsExactExecutableReader,
    OsOwnedRootDurableFacade,
    RunBinding,
    execute_hash_only_once,
)


REQUEST_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v6-owner-decision-request-2026-08-10.json"
REQUEST_SHA256 = "d9a91f50f493251eb267edf03154cfd99a4156d3b88ca32c0f9ce12eb15e4d3c"
REQUEST_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v6-owner-decision-request-independent-review-2026-08-10.json"
REQUEST_REVIEW_SHA256 = "ec452d1a90f8d45fee35547dff4bd03c1ba9b98e24eff2530b4b71da1668ab9d"
OWNER_ACCEPTANCE_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v6-owner-acceptance-2026-08-10.json"
OWNER_ACCEPTANCE_SHA256 = "57f5258b403685583de85274bd8835c91a185d5d272570cf99b26f04367a4322"
V5_RESULT_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v5-result-2026-08-10.json"
V5_RESULT_SHA256 = "91b52d013deec1479e762f4feea6e8c975c90a2bfde5650f8c72e44220795141"
V5_RESULT_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v5-result-independent-review-2026-08-10.json"
V5_RESULT_REVIEW_SHA256 = "d1792ca868b16e95f61832f79eb7450715eee70d7a8f0044aa6edae1e1bdd580"
HARNESS_PATH = "services/api/scripts/run_authenticated_wheel_prerun_inventory_v6.py"
HARNESS_SHA256 = "4dc2f9980feb9a16daa3bddb70fa0979f5f521aef3f7ef9cee5411c069af2f29"
HARNESS_TEST_PATH = "services/api/tests/test_authenticated_wheel_prerun_harness_v6.py"
HARNESS_TEST_SHA256 = "504ba57ec3b7d1d8aa327fe794901997fb5690341dc46278de83ac7221cf4b32"
ACTIVATION_PATH = "services/api/scripts/activate_authenticated_wheel_prerun_hash_only_v6.py"
ACTIVATION_TEST_PATH = "services/api/tests/test_authenticated_wheel_prerun_hash_only_activation_v6.py"
ACTIVATION_TEST_SHA256 = "9420348d939dda8e98d0e12e0b706e5a21298be338be21d991edf53af6d08c96"
IMPLEMENTATION_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v6-implementation-independent-review-2026-08-10.json"
MAX_BINDING_BYTES = 1024 * 1024

STATIC_BINDINGS = {
    REQUEST_PATH: REQUEST_SHA256,
    REQUEST_REVIEW_PATH: REQUEST_REVIEW_SHA256,
    OWNER_ACCEPTANCE_PATH: OWNER_ACCEPTANCE_SHA256,
    V5_RESULT_PATH: V5_RESULT_SHA256,
    V5_RESULT_REVIEW_PATH: V5_RESULT_REVIEW_SHA256,
    HARNESS_PATH: HARNESS_SHA256,
    HARNESS_TEST_PATH: HARNESS_TEST_SHA256,
    ACTIVATION_TEST_PATH: ACTIVATION_TEST_SHA256,
}


class ActivationReviewError(Exception):
    pass


class ActivationBindingError(Exception):
    pass


class ExactBindingReader:
    def read(self, path: str, expected_sha256: str | None = None) -> bytes:
        if type(path) is not str or not path or not path.isascii():
            raise ActivationBindingError("binding path must be non-empty ASCII")
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_BINDING_BYTES:
            raise ActivationBindingError(f"binding is not a bounded regular file: {path}")
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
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
                raise ActivationBindingError(f"binding identity changed: {path}")
            chunks: list[bytes] = []
            count = 0
            while count < opened.st_size:
                raw = os.read(descriptor, min(65536, opened.st_size - count))
                if not raw:
                    break
                chunks.append(raw)
                count += len(raw)
            if (
                count != opened.st_size
                or identity(os.fstat(descriptor)) != identity(opened)
                or identity(os.lstat(path)) != identity(opened)
            ):
                raise ActivationBindingError(f"binding identity changed while reading: {path}")
            result = b"".join(chunks)
        finally:
            os.close(descriptor)
        if expected_sha256 is not None and hashlib.sha256(result).hexdigest() != expected_sha256:
            raise ActivationBindingError(f"hash differs: {path}")
        return result


def _current_source_sha256() -> str:
    return hashlib.sha256(ExactBindingReader().read(ACTIVATION_PATH)).hexdigest()


def _validate_review(raw: bytes, source_sha256: str) -> None:
    try:
        review = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActivationReviewError("implementation review is not valid JSON") from exc
    expected_files = {
        ACTIVATION_PATH: source_sha256,
        ACTIVATION_TEST_PATH: ACTIVATION_TEST_SHA256,
        HARNESS_PATH: HARNESS_SHA256,
        HARNESS_TEST_PATH: HARNESS_TEST_SHA256,
    }
    if not all((
        review.get("verdict") == "pass",
        review.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        review.get("owner_acceptance") == {
            "path": OWNER_ACCEPTANCE_PATH,
            "sha256": OWNER_ACCEPTANCE_SHA256,
        },
        review.get("reviewed_files") == expected_files,
    )):
        raise ActivationReviewError("implementation review does not bind clean exact files")


def activate_once() -> tuple[bytes, bytes]:
    governance = ExactBindingReader()
    for path, expected_sha256 in STATIC_BINDINGS.items():
        governance.read(path, expected_sha256)
    source_sha256 = _current_source_sha256()
    _validate_review(governance.read(IMPLEMENTATION_REVIEW_PATH), source_sha256)

    binding = RunBinding()
    binding.validate()
    owned_root = OsAnchoredProvisioner().provision()
    try:
        reader = OsExactExecutableReader()
        durable = OsOwnedRootDurableFacade(owned_root)
        return execute_hash_only_once(binding, reader, durable)
    finally:
        os.close(owned_root.descriptor)


def main() -> int:
    activate_once()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
