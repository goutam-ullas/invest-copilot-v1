"""Exact, one-shot activation for the reviewed v4 hash-only harness."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from scripts.run_authenticated_wheel_prerun_inventory_v4 import (
    ACCEPTANCE_SHA256 as HARNESS_ACCEPTANCE_SHA256,
    CONFIG_SHA256,
    OsDurableFileSyscalls,
    OsReadSyscalls,
    RunBinding,
    TRUSTED_NONCE,
    TRUSTED_RUN_ID,
    execute_dormant_hash_only_once,
)


REQUEST_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v5-owner-decision-request-2026-08-10.json"
REQUEST_SHA256 = "d25c56e8531cc0066af07ce27f981e722f41fba6eb18f3d2c3b7f14e9ef98cf0"
REQUEST_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v5-owner-decision-request-independent-review-2026-08-10.json"
REQUEST_REVIEW_SHA256 = "dc9a98e1d9cead9dc03d41a637b200312c314cc911788f1814481bf3cdf0bbb2"
OWNER_ACCEPTANCE_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v5-owner-acceptance-2026-08-10.json"
OWNER_ACCEPTANCE_SHA256 = "0b172becd4204731a57c302a0d1f2e1e2a51ff28dec03fc0460c3486202d1137"
HARNESS_PATH = "services/api/scripts/run_authenticated_wheel_prerun_inventory_v4.py"
HARNESS_SHA256 = "700da09b6b9f154eca6830f577b5acc8067cfab2ccec06416cd47932462a76cc"
HARNESS_TEST_PATH = "services/api/tests/test_authenticated_wheel_prerun_harness_v4.py"
HARNESS_TEST_SHA256 = "bbaee9f9603e29c869e0d14224ae0e759601dae17889f378754fb3838eff38ac"
CONFIG_PATH = "services/api/config/fund_execution/pilot_project_owner_wheel_prerun_inventory_v3.json"
CONFIG_FILE_SHA256 = "ff78bd158654311630104b1a681a468f4a2b5287433d39dc4f5032fcbb79ddae"
ACTIVATION_PATH = "services/api/scripts/activate_authenticated_wheel_prerun_hash_only_v5.py"
ACTIVATION_TEST_PATH = "services/api/tests/test_authenticated_wheel_prerun_hash_only_activation_v5.py"
ACTIVATION_TEST_SHA256 = "c2f9762e1afea01c37e62aea65a72f5a5f8c72212e172ee28d977ba95525e9b4"
ACTIVATION_REVIEW_PATH = "docs/fund/fund-authenticated-wheel-inventory-prerun-hash-only-v5-activation-independent-review-2026-08-10.json"
MAX_BINDING_BYTES = 1024 * 1024

STATIC_BINDINGS = {
    REQUEST_PATH: REQUEST_SHA256,
    REQUEST_REVIEW_PATH: REQUEST_REVIEW_SHA256,
    OWNER_ACCEPTANCE_PATH: OWNER_ACCEPTANCE_SHA256,
    HARNESS_PATH: HARNESS_SHA256,
    HARNESS_TEST_PATH: HARNESS_TEST_SHA256,
    CONFIG_PATH: CONFIG_FILE_SHA256,
    ACTIVATION_TEST_PATH: ACTIVATION_TEST_SHA256,
}


class ActivationError(Exception):
    pass


class ActivationBindingError(ActivationError):
    pass


class ActivationReviewError(ActivationError):
    pass


class ExactBindingReader:
    """Small no-follow reader used only for exact governance artifacts."""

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
                chunk = os.read(descriptor, min(65536, opened.st_size - count))
                if not chunk:
                    break
                chunks.append(chunk)
                count += len(chunk)
            after_descriptor = os.fstat(descriptor)
            after_path = os.lstat(path)
            if count != opened.st_size or identity(after_descriptor) != identity(opened) or identity(after_path) != identity(opened):
                raise ActivationBindingError(f"binding identity changed while reading: {path}")
            raw = b"".join(chunks)
        finally:
            os.close(descriptor)
        if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ActivationBindingError(f"hash differs: {path}")
        return raw


def _current_source_sha256() -> str:
    return hashlib.sha256(ExactBindingReader().read(ACTIVATION_PATH)).hexdigest()


def _compiled_binding() -> RunBinding:
    return RunBinding(
        run_id=TRUSTED_RUN_ID,
        nonce=TRUSTED_NONCE,
        acceptance_sha256=HARNESS_ACCEPTANCE_SHA256,
        config_sha256=CONFIG_SHA256,
        mode="hash_only",
    )


def _validate_review(raw: bytes, source_sha256: str) -> None:
    try:
        review = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActivationReviewError("activation review is not valid JSON") from exc
    expected_severity = {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
    checks = (
        review.get("verdict") == "pass",
        review.get("severity_counts") == expected_severity,
        review.get("owner_acceptance") == {
            "path": OWNER_ACCEPTANCE_PATH,
            "sha256": OWNER_ACCEPTANCE_SHA256,
        },
        review.get("reviewed_activation") == {
            "path": ACTIVATION_PATH,
            "sha256": source_sha256,
        },
        review.get("reviewed_tests") == {
            "path": ACTIVATION_TEST_PATH,
            "sha256": ACTIVATION_TEST_SHA256,
        },
    )
    if not all(checks):
        raise ActivationReviewError("activation review does not bind the clean exact hashes")


def activate_once() -> tuple[bytes, bytes]:
    verifier = ExactBindingReader()
    for path, expected_sha256 in STATIC_BINDINGS.items():
        verifier.read(path, expected_sha256)
    source_sha256 = _current_source_sha256()
    review_raw = verifier.read(ACTIVATION_REVIEW_PATH)
    _validate_review(review_raw, source_sha256)

    binding = _compiled_binding()
    binding.validate()
    read_syscalls = OsReadSyscalls()
    durable_syscalls = OsDurableFileSyscalls()
    return execute_dormant_hash_only_once(binding, read_syscalls, durable_syscalls)


def main() -> int:
    activate_once()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
