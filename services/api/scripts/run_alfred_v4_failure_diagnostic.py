"""Run the accepted ALFRED v4 value-blind diagnostic and provenance construction once."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.alfred_v4_failure_diagnostic import (  # noqa: E402
    DESIGN_REVIEW_SHA256,
    DESIGN_SHA256,
    DiagnosticError,
    MANIFEST_HASH,
    OWNER_ACCEPTANCE_SHA256,
    PACKAGE_FILE_SHA256,
    ZERO_AUTHORITY,
    require_governance,
    scan_successor_package,
    sha256_file,
)
from app.fund_policy.alfred_v4_predecessor_provenance import (  # noqa: E402
    CONTINUATION_DESIGN_CHAIN,
    CONTINUATION_IMPLEMENTATION_BINDING,
    CONTINUATION_IMPLEMENTATION_REVIEW_SHA256,
    CONTINUATION_OWNER_ACCEPTANCE_SHA256,
    PAGINATION_DESIGN_CHAIN,
    PAGINATION_OWNER_ACCEPTANCE_SHA256,
    PAGINATION_SOURCE_STATE_SHA256,
    PARTIAL_RUN_STATE_SHA256,
    construct_predecessor_bundle,
    validate_constructed_predecessor_bundle,
)
from app.fund_policy.raw_source_archive import canonical_bytes  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
RUN_STATE_PATH = (
    ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/alfred-v4-failure-diagnostic/run-state.json"
)
IMPLEMENTATION_REVIEW_ARTIFACT = (
    "stage4_alfred_v4_failure_diagnostic_and_provenance_implementation_independent_review"
)
CONTINUATION_IMPLEMENTATION_REVIEW_ARTIFACT = (
    "stage4_alfred_v4_provenance_continuation_implementation_independent_review"
)
PAGINATION_IMPLEMENTATION_REVIEW_ARTIFACT = (
    "stage4_alfred_v4_output1_chunk_pagination_remediation_v5_implementation_independent_review"
)
DIAGNOSTIC_EXECUTION_BINDING = {
    "cli_sha256": "77cab9298a9cd5a5d14cd2c0786816661538f59e4dcb676d1f9830d972a46765",
    "diagnostic_module_sha256": "d702bd0e9c26596c57ff930b9b9c351209213986a418a137121374a2287ce774",
    "diagnostic_tests_sha256": "adb135c1f07a8e253aa71e1a0d5e726e7d7b40fade12e2974757041f77c210bd",
    "provenance_module_sha256": "031440c5c3b21d3569d8e34527fbc2ceb6db85127741a9acc5f7b3d42109688c",
    "provenance_tests_sha256": "d395e9217f805f9fc067bdd1c5dee1d8da3b06c3b5a54b3e236910d7ea65e650",
}
DIAGNOSTIC_EXECUTION_REVIEW_SHA256 = (
    "d4c64501923ea9519f80101c5d6bc23ed593f0d0e62760743fc7e8320e2141b2"
)
ORIGINAL_IDENTITY = {
    "design_review_sha256": DESIGN_REVIEW_SHA256,
    "design_sha256": DESIGN_SHA256,
    "implementation": DIAGNOSTIC_EXECUTION_BINDING,
    "implementation_review_sha256": DIAGNOSTIC_EXECUTION_REVIEW_SHA256,
    "owner_acceptance_sha256": OWNER_ACCEPTANCE_SHA256,
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "package_sha256": PACKAGE_FILE_SHA256,
}
PARTIAL_REPORT_SHA256 = "0ef20fd22c95a8bc449e7aaaacf28ec57e1647c51059930585a36b179f2ea2a2"
PARTIAL_RECEIPT_SHA256 = "5bfe99d92ff4d2e4c9e90eb9f8b813a6a4164659e9165b2fc6b79660c789250c"
ORIGINAL_RUN_IDENTITY_SHA256 = (
    "7a76cc0182ccb203b35c073228dc0b7c1c77a835e7adba36ded3370d8f4ba00a"
)


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_private(path: Path, value: object) -> str:
    payload = canonical_bytes(value) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    if stat.S_IMODE(path.parent.stat().st_mode) != 0o700:
        raise DiagnosticError("private output directory permissions are invalid")
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
        if stat.S_IMODE(temporary.stat().st_mode) != 0o600:
            raise DiagnosticError("private temporary-file permissions are invalid")
        temporary.replace(path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)
    return hashlib.sha256(payload).hexdigest()


def _write_public(path: Path, value: object) -> str:
    payload = canonical_bytes(value) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
        temporary.replace(path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)
    return hashlib.sha256(payload).hexdigest()


def _load_canonical(path: Path, expected_sha256: str) -> dict:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise DiagnosticError("resumed artifact hash mismatch")
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("resumed artifact is invalid JSON") from exc
    if not isinstance(value, dict) or raw != canonical_bytes(value) + b"\n":
        raise DiagnosticError("resumed artifact is not canonical")
    return value


def _write_run_state(path: Path, state: dict, *, create: bool = False) -> None:
    payload = canonical_bytes(state) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    if create:
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
        _fsync_directory(path.parent)
        return
    _write_private(path, state)


@contextmanager
def exclusive_run_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    os.chmod(path, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise DiagnosticError("the bounded diagnostic run is active elsewhere") from exc
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def claim_or_resume_run(
    path: Path,
    *,
    binding: dict[str, str],
    implementation_review_sha256: str,
    package: Path,
    private_report: Path,
    public_receipt: Path,
    private_bundle: Path,
) -> dict:
    identity_payload = {
        "design_sha256": DESIGN_SHA256,
        "design_review_sha256": DESIGN_REVIEW_SHA256,
        "owner_acceptance_sha256": OWNER_ACCEPTANCE_SHA256,
        "package_sha256": PACKAGE_FILE_SHA256,
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "implementation": binding,
        "implementation_review_sha256": implementation_review_sha256,
    }
    run_identity = hashlib.sha256(canonical_bytes(identity_payload)).hexdigest()
    paths = {
        "package": str(package.expanduser().resolve()),
        "private_report": str(private_report.expanduser().resolve()),
        "public_receipt": str(public_receipt.expanduser().resolve()),
        "private_provenance_bundle": str(private_bundle.expanduser().resolve()),
    }
    initial = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_v4_failure_diagnostic_durable_run_state",
        "run_identity_sha256": run_identity,
        "identity": identity_payload,
        "paths": paths,
        "step": "claimed",
        "revision": 0,
        "completed": False,
        "artifact_hashes": {},
    }
    _write_run_state(path, initial, create=True)
    raw = path.read_bytes()
    try:
        state = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("durable run state is invalid") from exc
    if raw != canonical_bytes(state) + b"\n":
        raise DiagnosticError("durable run state is not canonical")
    if (
        state.get("artifact") != initial["artifact"]
        or state.get("run_identity_sha256") != run_identity
        or state.get("identity") != identity_payload
        or state.get("paths") != paths
    ):
        raise DiagnosticError("a different durable diagnostic run is already claimed")
    if state.get("completed") is True or state.get("step") == "completed":
        raise DiagnosticError("the exactly-one diagnostic run is already completed")
    expected_presence = {
        "claimed": {(False, False, False), (True, False, False)},
        "report_written": {(True, False, False), (True, True, False)},
        # The bundle may already exist after an atomic write followed by a crash.
        "receipt_written": {(True, True, False), (True, True, True)},
    }
    step = state.get("step")
    if step not in expected_presence:
        raise DiagnosticError("durable run state step is invalid")
    actual_presence = tuple(
        Path(paths[key]).exists()
        for key in ("private_report", "public_receipt", "private_provenance_bundle")
    )
    if actual_presence not in expected_presence[step]:
        raise DiagnosticError("durable run artifacts differ from claimed step")
    expected_hash_keys = {
        "claimed": set(),
        "report_written": {"private_report_sha256"},
        "receipt_written": {"private_report_sha256", "public_receipt_sha256"},
    }
    artifact_hashes = state.get("artifact_hashes")
    if (
        set(state)
        != {
            "schema_version",
            "artifact",
            "run_identity_sha256",
            "identity",
            "paths",
            "step",
            "revision",
            "completed",
            "artifact_hashes",
        }
        or not isinstance(state.get("revision"), int)
        or state["revision"] < 0
        or not isinstance(artifact_hashes, dict)
        or set(artifact_hashes) != expected_hash_keys[step]
        or any(
            not isinstance(value, str) or len(value) != 64
            for value in artifact_hashes.values()
        )
    ):
        raise DiagnosticError("durable run state schema is invalid")
    return state


def advance_run_state(path: Path, state: dict, step: str, **artifact_hashes: str) -> dict:
    allowed = {
        "claimed": "report_written",
        "report_written": "receipt_written",
        "receipt_written": "completed",
        "provenance_continuation_authorized": "completed",
        "provenance_pagination_remediation_authorized": "completed",
    }
    if allowed.get(state.get("step")) != step:
        raise DiagnosticError("durable run transition is invalid")
    try:
        current_raw = path.read_bytes()
        current = json.loads(current_raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("durable run compare-and-swap read failed") from exc
    if current_raw != canonical_bytes(current) + b"\n" or current != state:
        raise DiagnosticError("durable run compare-and-swap conflict")
    updated = {
        **state,
        "step": step,
        "revision": state["revision"] + 1,
        "completed": step == "completed",
        "artifact_hashes": {**state.get("artifact_hashes", {}), **artifact_hashes},
    }
    _write_run_state(path, updated)
    return updated


def implementation_binding() -> dict[str, str]:
    return {
        "diagnostic_module_sha256": sha256_file(
            ROOT / "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py"
        ),
        "provenance_module_sha256": sha256_file(
            ROOT / "services/api/app/fund_policy/alfred_v4_predecessor_provenance.py"
        ),
        "cli_sha256": sha256_file(Path(__file__).resolve()),
        "diagnostic_tests_sha256": sha256_file(
            ROOT / "services/api/tests/test_alfred_v4_failure_diagnostic.py"
        ),
        "provenance_tests_sha256": sha256_file(
            ROOT / "services/api/tests/test_alfred_v4_predecessor_provenance.py"
        ),
    }


def require_implementation_review(path: Path, binding: dict[str, str]) -> str:
    review_path = path.expanduser().resolve()
    try:
        raw = review_path.read_bytes()
        review = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("implementation review is unavailable or invalid") from exc
    if raw != canonical_bytes(review) + b"\n":
        raise DiagnosticError("implementation review is not canonical")
    if (
        review.get("artifact") != IMPLEMENTATION_REVIEW_ARTIFACT
        or review.get("reviewed_design_sha256") != DESIGN_SHA256
        or review.get("reviewed_design_review_sha256") != DESIGN_REVIEW_SHA256
        or review.get("owner_acceptance_sha256") != OWNER_ACCEPTANCE_SHA256
        or review.get("implementation_binding") != binding
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("disposition", {}).get("accepted_for_exactly_one_bounded_offline_run")
        is not True
        or any(
            review.get("authority", {}).get(key) is not False
            for key in ZERO_AUTHORITY
        )
    ):
        raise DiagnosticError("implementation review activation gate failed")
    return hashlib.sha256(raw).hexdigest()


def require_continuation_governance(root: Path) -> None:
    bindings = (
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v1-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v1_design_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v1-independent-review-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v1_review_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v2-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v2_design_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v2-independent-review-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v2_review_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v3-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v3_design_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v3-independent-review-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v3_review_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v4-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v4_design_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-proposal-v4-independent-review-2026-08-09.json",
            CONTINUATION_DESIGN_CHAIN["v4_review_sha256"],
        ),
        (
            "stage4-alfred-v4-provenance-continuation-remediation-owner-acceptance-2026-08-09.json",
            CONTINUATION_OWNER_ACCEPTANCE_SHA256,
        ),
        (
            "stage4-alfred-v4-provenance-continuation-implementation-independent-review-2026-08-09.json",
            CONTINUATION_IMPLEMENTATION_REVIEW_SHA256,
        ),
    )
    for name, expected in bindings:
        if sha256_file(root / "docs/fund" / name) != expected:
            raise DiagnosticError("continuation governance binding mismatch")


def require_pagination_governance(root: Path) -> None:
    bindings = (
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v1-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v1_design_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v1-independent-review-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v1_review_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v2-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v2_design_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v2-independent-review-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v2_review_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v3-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v3_design_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v3-independent-review-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v3_review_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v4-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v4_design_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v4-independent-review-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v4_review_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-owner-acceptance-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v4_owner_acceptance_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-preimplementation-audit-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["preimplementation_audit_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v5-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v5_design_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-proposal-v5-independent-review-2026-08-09.json",
            PAGINATION_DESIGN_CHAIN["v5_review_sha256"],
        ),
        (
            "stage4-alfred-v4-output1-chunk-pagination-remediation-v5-owner-acceptance-2026-08-09.json",
            PAGINATION_OWNER_ACCEPTANCE_SHA256,
        ),
    )
    for name, expected in bindings:
        if sha256_file(root / "docs/fund" / name) != expected:
            raise DiagnosticError("pagination governance binding mismatch")


def require_pagination_implementation_review(
    path: Path, binding: dict[str, str]
) -> str:
    try:
        raw = path.expanduser().resolve().read_bytes()
        review = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("pagination implementation review is unavailable") from exc
    if raw != canonical_bytes(review) + b"\n":
        raise DiagnosticError("pagination implementation review is not canonical")
    if (
        set(review)
        != {
            "artifact",
            "reviewed_pagination_design_chain",
            "owner_acceptance_sha256",
            "source_revision_3_state_sha256",
            "implementation_binding",
            "severity_counts",
            "disposition",
            "economic_values_inspected_or_emitted",
            "authority",
        }
        or review.get("artifact") != PAGINATION_IMPLEMENTATION_REVIEW_ARTIFACT
        or review.get("reviewed_pagination_design_chain") != PAGINATION_DESIGN_CHAIN
        or review.get("owner_acceptance_sha256")
        != PAGINATION_OWNER_ACCEPTANCE_SHA256
        or review.get("source_revision_3_state_sha256")
        != PAGINATION_SOURCE_STATE_SHA256
        or review.get("implementation_binding") != binding
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("disposition")
        != {"accepted_for_existing_single_provenance_continuation": True}
        or review.get("economic_values_inspected_or_emitted") is not False
        or review.get("authority") != {"diagnostic_rerun": False, **ZERO_AUTHORITY}
    ):
        raise DiagnosticError("pagination implementation review activation failed")
    return hashlib.sha256(raw).hexdigest()


def require_continuation_implementation_review(
    path: Path, binding: dict[str, str]
) -> str:
    review_path = path.expanduser().resolve()
    try:
        raw = review_path.read_bytes()
        review = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("continuation implementation review is unavailable") from exc
    if raw != canonical_bytes(review) + b"\n":
        raise DiagnosticError("continuation implementation review is not canonical")
    if (
        set(review)
        != {
            "artifact",
            "reviewed_continuation_design_chain",
            "owner_acceptance_sha256",
            "implementation_binding",
            "severity_counts",
            "disposition",
            "economic_values_inspected_or_emitted",
            "authority",
        }
        or review.get("artifact") != CONTINUATION_IMPLEMENTATION_REVIEW_ARTIFACT
        or review.get("reviewed_continuation_design_chain") != CONTINUATION_DESIGN_CHAIN
        or review.get("owner_acceptance_sha256")
        != CONTINUATION_OWNER_ACCEPTANCE_SHA256
        or review.get("implementation_binding") != binding
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("disposition")
        != {"accepted_for_same_single_run_provenance_continuation": True}
        or review.get("economic_values_inspected_or_emitted") is not False
        or review.get("authority")
        != {"diagnostic_rerun": False, **ZERO_AUTHORITY}
    ):
        raise DiagnosticError("continuation implementation review activation failed")
    return hashlib.sha256(raw).hexdigest()


def migrate_or_resume_pagination_state(
    path: Path,
    *,
    args: argparse.Namespace,
    pagination_binding: dict[str, str],
    pagination_review_sha256: str,
) -> dict:
    raw = path.read_bytes()
    try:
        state = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("continuation source state is invalid") from exc
    if raw != canonical_bytes(state) + b"\n":
        raise DiagnosticError("continuation source state is not canonical")
    paths = {
        "package": str(args.package.expanduser().resolve()),
        "private_report": str(args.private_report.expanduser().resolve()),
        "public_receipt": str(args.public_receipt.expanduser().resolve()),
        "private_provenance_bundle": str(
            args.private_provenance_bundle.expanduser().resolve()
        ),
    }
    generation_1 = {
        "design_chain": CONTINUATION_DESIGN_CHAIN,
        "owner_acceptance_sha256": CONTINUATION_OWNER_ACCEPTANCE_SHA256,
        "implementation": CONTINUATION_IMPLEMENTATION_BINDING,
        "implementation_review_sha256": CONTINUATION_IMPLEMENTATION_REVIEW_SHA256,
    }
    generation_2 = {
        "design_chain": PAGINATION_DESIGN_CHAIN,
        "owner_acceptance_sha256": PAGINATION_OWNER_ACCEPTANCE_SHA256,
        "implementation": pagination_binding,
        "implementation_review_sha256": pagination_review_sha256,
        "source_revision_3_state_sha256": PAGINATION_SOURCE_STATE_SHA256,
    }
    if hashlib.sha256(raw).hexdigest() == PAGINATION_SOURCE_STATE_SHA256:
        if (
            set(state)
            != {
                "schema_version",
                "artifact",
                "run_identity_sha256",
                "identity",
                "paths",
                "step",
                "revision",
                "completed",
                "artifact_hashes",
                "source_receipt_written_state_sha256",
                "diagnostic_execution",
                "continuation",
            }
            or state.get("schema_version") != "2.0"
            or state.get("artifact")
            != "stage4_alfred_v4_provenance_continuation_durable_run_state"
            or state.get("step") != "provenance_continuation_authorized"
            or state.get("revision") != 3
            or state.get("completed") is not False
            or state.get("run_identity_sha256") != ORIGINAL_RUN_IDENTITY_SHA256
            or state.get("identity") != ORIGINAL_IDENTITY
            or hashlib.sha256(canonical_bytes(state.get("identity"))).hexdigest()
            != ORIGINAL_RUN_IDENTITY_SHA256
            or state.get("paths") != paths
            or state.get("source_receipt_written_state_sha256")
            != PARTIAL_RUN_STATE_SHA256
            or state.get("diagnostic_execution")
            != {
                "implementation": DIAGNOSTIC_EXECUTION_BINDING,
                "implementation_review_sha256": DIAGNOSTIC_EXECUTION_REVIEW_SHA256,
            }
            or state.get("continuation") != generation_1
            or state.get("artifact_hashes")
            != {
                "private_report_sha256": PARTIAL_REPORT_SHA256,
                "public_receipt_sha256": PARTIAL_RECEIPT_SHA256,
            }
            or args.private_provenance_bundle.exists()
        ):
            raise DiagnosticError("continuation source-state contract mismatch")
        if sha256_file(args.private_report) != PARTIAL_REPORT_SHA256:
            raise DiagnosticError("continuation private report hash mismatch")
        if sha256_file(args.public_receipt) != PARTIAL_RECEIPT_SHA256:
            raise DiagnosticError("continuation public receipt hash mismatch")
        migrated = {
            **state,
            "schema_version": "3.0",
            "step": "provenance_pagination_remediation_authorized",
            "revision": 4,
            "pagination_source_state_sha256": PAGINATION_SOURCE_STATE_SHA256,
            "generation_2": generation_2,
        }
        current_raw = path.read_bytes()
        if current_raw != raw:
            raise DiagnosticError("continuation state migration compare-and-swap conflict")
        _write_run_state(path, migrated)
        return migrated
    expected_keys = {
        "schema_version",
        "artifact",
        "run_identity_sha256",
        "identity",
        "paths",
        "step",
        "revision",
        "completed",
        "artifact_hashes",
        "source_receipt_written_state_sha256",
        "diagnostic_execution",
        "continuation",
        "pagination_source_state_sha256",
        "generation_2",
    }
    if (
        set(state) != expected_keys
        or state.get("schema_version") != "3.0"
        or state.get("artifact")
        != "stage4_alfred_v4_provenance_continuation_durable_run_state"
        or state.get("run_identity_sha256") != ORIGINAL_RUN_IDENTITY_SHA256
        or state.get("identity") != ORIGINAL_IDENTITY
        or hashlib.sha256(canonical_bytes(state.get("identity"))).hexdigest()
        != ORIGINAL_RUN_IDENTITY_SHA256
        or state.get("paths") != paths
        or state.get("source_receipt_written_state_sha256")
        != PARTIAL_RUN_STATE_SHA256
        or state.get("diagnostic_execution")
        != {
            "implementation": DIAGNOSTIC_EXECUTION_BINDING,
            "implementation_review_sha256": DIAGNOSTIC_EXECUTION_REVIEW_SHA256,
        }
        or state.get("continuation") != generation_1
        or state.get("pagination_source_state_sha256")
        != PAGINATION_SOURCE_STATE_SHA256
        or state.get("generation_2") != generation_2
        or state.get("artifact_hashes", {}).get("private_report_sha256")
        != PARTIAL_REPORT_SHA256
        or state.get("artifact_hashes", {}).get("public_receipt_sha256")
        != PARTIAL_RECEIPT_SHA256
    ):
        raise DiagnosticError("migrated continuation state contract mismatch")
    expected_artifact_hash_keys = (
        {
            "private_report_sha256",
            "public_receipt_sha256",
            "bundle_file_sha256",
            "internal_bundle_sha256",
        }
        if state.get("step") == "completed"
        else {"private_report_sha256", "public_receipt_sha256"}
    )
    if set(state.get("artifact_hashes", {})) != expected_artifact_hash_keys:
        raise DiagnosticError("migrated continuation artifact hashes are invalid")
    if any(
        not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
        for value in state["artifact_hashes"].values()
    ):
        raise DiagnosticError("migrated continuation artifact hash is malformed")
    if state.get("completed") is True or state.get("step") == "completed":
        if not (
            state.get("completed") is True
            and state.get("step") == "completed"
            and state.get("revision") == 5
        ):
            raise DiagnosticError("completed continuation state contract mismatch")
        raise DiagnosticError("the same single-run continuation is already completed")
    if (
        state.get("completed") is not False
        or state.get("step") != "provenance_pagination_remediation_authorized"
        or state.get("revision") != 4
    ):
        raise DiagnosticError("migrated continuation state step is invalid")
    if sha256_file(args.private_report) != PARTIAL_REPORT_SHA256:
        raise DiagnosticError("continuation private report hash mismatch")
    if sha256_file(args.public_receipt) != PARTIAL_RECEIPT_SHA256:
        raise DiagnosticError("continuation public receipt hash mismatch")
    return state


def _run(args: argparse.Namespace) -> None:
    require_governance(ROOT)
    binding = implementation_binding()
    review_sha256 = require_implementation_review(args.implementation_review, binding)
    state = claim_or_resume_run(
        RUN_STATE_PATH,
        binding=binding,
        implementation_review_sha256=review_sha256,
        package=args.package,
        private_report=args.private_report,
        public_receipt=args.public_receipt,
        private_bundle=args.private_provenance_bundle,
    )
    if state["step"] == "claimed":
        _manifest, report = scan_successor_package(args.package)
        if args.private_report.exists():
            report_sha256 = sha256_file(args.private_report)
            if _load_canonical(args.private_report, report_sha256) != report:
                raise DiagnosticError("crash-resumed private report differs from recomputation")
        else:
            report_sha256 = _write_private(args.private_report, report)
        state = advance_run_state(
            RUN_STATE_PATH, state, "report_written", private_report_sha256=report_sha256
        )
    else:
        report_sha256 = state["artifact_hashes"]["private_report_sha256"]
        report = _load_canonical(args.private_report, report_sha256)
    receipt = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_v4_value_blind_failure_diagnostic_public_receipt",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "governance": {
            "design_sha256": DESIGN_SHA256,
            "design_review_sha256": DESIGN_REVIEW_SHA256,
            "owner_acceptance_sha256": OWNER_ACCEPTANCE_SHA256,
            "implementation": binding,
            "implementation_review_sha256": review_sha256,
        },
        "sealed_input": {
            "package_sha256": PACKAGE_FILE_SHA256,
            "manifest_hash": MANIFEST_HASH,
        },
        "private_report_sha256": report_sha256,
        "result": {
            "exactly_once_entry_classification": report["diagnostic"][
                "exactly_once_entry_classification"
            ],
            "pass_neutral_structural_equality": report["diagnostic"][
                "pass_neutral_structural_equality"
            ],
            "normalized_request_lineage_equality": report["diagnostic"][
                "normalized_request_lineage_equality"
            ],
            "raw_provider_byte_equality": report["diagnostic"][
                "raw_provider_byte_equality"
            ],
            "series": [
                {
                    "series_id": row["series_id"],
                    "exact_column_invariant_passed": row[
                        "exact_column_invariant_passed"
                    ],
                    "subset_column_invariant_passed": row[
                        "subset_column_invariant_passed"
                    ],
                    "requested_column_coverage_passed": row[
                        "requested_column_coverage_passed"
                    ],
                    "outputs_3_and_4": row["outputs_3_and_4"],
                }
                for row in report["diagnostic"]["series"]
            ],
        },
        "economic_values_materialized_compared_or_emitted": False,
        "dynamic_names_or_dates_emitted": False,
        "bundle_binding": False,
        "authority": {"value_blind_offline_diagnostic_completed": True, **ZERO_AUTHORITY},
    }
    if state["step"] == "report_written":
        if args.public_receipt.exists():
            receipt_sha256 = sha256_file(args.public_receipt)
            if _load_canonical(args.public_receipt, receipt_sha256) != receipt:
                raise DiagnosticError("crash-resumed public receipt differs from recomputation")
        else:
            receipt_sha256 = _write_public(args.public_receipt, receipt)
        state = advance_run_state(
            RUN_STATE_PATH, state, "receipt_written", public_receipt_sha256=receipt_sha256
        )
    else:
        receipt_sha256 = state["artifact_hashes"]["public_receipt_sha256"]
        _load_canonical(args.public_receipt, receipt_sha256)
    raise DiagnosticError(
        "provenance construction requires the accepted continuation gate"
    )


def construct_bundle_from_database(validation_kwargs: dict) -> dict:
    _ensure_env()
    from app.db import get_engine

    engine = get_engine()
    with engine.connect() as conn:
        return construct_predecessor_bundle(conn, **validation_kwargs)


def require_exact_source_reconstruction(bundle: dict, reconstructed: dict) -> None:
    if bundle != reconstructed:
        raise DiagnosticError(
            "crash-resumed provenance bundle differs from source reconstruction"
        )


def _run_continuation(args: argparse.Namespace) -> None:
    require_governance(ROOT)
    require_continuation_governance(ROOT)
    require_pagination_governance(ROOT)
    pagination_binding = implementation_binding()
    pagination_review_sha256 = require_pagination_implementation_review(
        args.implementation_review, pagination_binding
    )
    state = migrate_or_resume_pagination_state(
        RUN_STATE_PATH,
        args=args,
        pagination_binding=pagination_binding,
        pagination_review_sha256=pagination_review_sha256,
    )
    report = _load_canonical(args.private_report, PARTIAL_REPORT_SHA256)
    _load_canonical(args.public_receipt, PARTIAL_RECEIPT_SHA256)
    if report.get("artifact") != (
        "stage4_alfred_v4_value_blind_failure_diagnostic_private_report"
    ):
        raise DiagnosticError("continuation private report artifact mismatch")
    validation_kwargs = {
        "diagnostic_report_sha256": PARTIAL_REPORT_SHA256,
        "diagnostic_receipt_sha256": PARTIAL_RECEIPT_SHA256,
        "diagnostic_implementation_binding": DIAGNOSTIC_EXECUTION_BINDING,
        "diagnostic_implementation_review_sha256": (
            DIAGNOSTIC_EXECUTION_REVIEW_SHA256
        ),
        "continuation_implementation_binding": CONTINUATION_IMPLEMENTATION_BINDING,
        "continuation_implementation_review_sha256": (
            CONTINUATION_IMPLEMENTATION_REVIEW_SHA256
        ),
        "pagination_implementation_binding": pagination_binding,
        "pagination_implementation_review_sha256": pagination_review_sha256,
    }
    reconstructed = construct_bundle_from_database(validation_kwargs)
    validate_constructed_predecessor_bundle(reconstructed, **validation_kwargs)
    if args.private_provenance_bundle.exists():
        bundle_file_sha256 = sha256_file(args.private_provenance_bundle)
        bundle = _load_canonical(
            args.private_provenance_bundle, bundle_file_sha256
        )
        validate_constructed_predecessor_bundle(bundle, **validation_kwargs)
        require_exact_source_reconstruction(bundle, reconstructed)
    else:
        bundle = reconstructed
        bundle_file_sha256 = _write_private(
            args.private_provenance_bundle, bundle
        )
    state = advance_run_state(
        RUN_STATE_PATH,
        state,
        "completed",
        bundle_file_sha256=bundle_file_sha256,
        internal_bundle_sha256=bundle["internal_bundle_sha256"],
    )
    print(
        json.dumps(
            {
                "private_report_sha256": PARTIAL_REPORT_SHA256,
                "public_receipt_sha256": PARTIAL_RECEIPT_SHA256,
                "bundle_file_sha256": bundle_file_sha256,
                "internal_bundle_sha256": bundle["internal_bundle_sha256"],
                "completed_state_sha256": sha256_file(RUN_STATE_PATH),
            },
            sort_keys=True,
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--private-report", type=Path, required=True)
    parser.add_argument("--public-receipt", type=Path, required=True)
    parser.add_argument("--private-provenance-bundle", type=Path, required=True)
    parser.add_argument("--implementation-review", type=Path, required=True)
    args = parser.parse_args()
    with exclusive_run_lock(RUN_STATE_PATH.with_name("run.lock")):
        for output in (
            args.private_report,
            args.public_receipt,
            args.private_provenance_bundle,
            RUN_STATE_PATH,
        ):
            output.with_name(output.name + ".tmp").unlink(missing_ok=True)
        if RUN_STATE_PATH.exists():
            _run_continuation(args)
        else:
            _run(args)


if __name__ == "__main__":
    main()
