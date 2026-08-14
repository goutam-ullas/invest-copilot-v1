"""Fail-closed independent review for strategic foundation disposition v2."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-foundation-disposition-v2-independent-review-2026-08-08.json"
REVIEW_SHA256 = "b9350c0e759ec8fc388576a7fddbfcc0aaba74c039763fd2ec6c6618d01845a4"
MAX_ARTIFACT_BYTES = 2_000_000

REVIEWED_PACKAGE = {
    "disposition": (
        "docs/fund/stage4-strategic-foundation-disposition-v2-2026-08-08.json",
        "86d38ec52f1f807e54b2c3597cd4189a3c8e12617f06083d73a56f9c6378d93f",
    ),
    "validator": (
        "services/api/app/fund_policy/strategic_foundation_disposition_v2.py",
        "0c54a91869dbab939a8567d70935b749c20901c715edb71b3843853c6ba104ff",
    ),
    "tests": (
        "services/api/tests/test_strategic_foundation_disposition_v2.py",
        "54daa27546cc2e7f1f91d834f8383ff6dd5c324a2cf9feeeb0e4721108cedfad",
    ),
}

UPSTREAM = {
    "accepted_v10_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json",
        "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6",
    ),
    "accepted_v11_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json",
        "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694",
    ),
    "rejected_power_v1_review": (
        "docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json",
        "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500",
    ),
    "rejected_power_v2_review": (
        "docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json",
        "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655",
    ),
    "rejected_power_v3_review": (
        "docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-independent-review-2026-08-08.json",
        "86dbb2581a245a37241940b7741b04f04bfe197b36c5889c47c2e9bd56ee77df",
    ),
    "rejected_disposition_v1_review": (
        "docs/fund/stage4-strategic-foundation-disposition-independent-review-2026-08-08.json",
        "cb2633b1d9e92dd80af93cd1fc3db91d79b73fddadcb5fbbd6e42be603ff26c4",
    ),
}

TOP_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "reviewer_role",
    "status",
    "reviewed_package",
    "bound_upstream_artifacts",
    "review_scope",
    "findings",
    "assurances",
    "verdict",
}

FALSE_AUTHORITIES = {
    "exact_package_accepted",
    "baseline_preregistration_development_authorized",
    "weights_authorized",
    "outcome_access_authorized",
    "power_or_calibration_authorized",
    "empirical_winner_selection_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}


def _read_regular_beneath(repo_root: Path, relative: str) -> bytes:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or any(part in {"", ".", ".."} for part in pure.parts):
        raise ValueError("review path is not a confined relative path")

    root = repo_root.resolve(strict=True)
    current = root
    for part in pure.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("review path contains a symlink")

    resolved = current.resolve(strict=True)
    if root not in resolved.parents:
        raise ValueError("review path escapes repository root")

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(resolved, flags)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_ARTIFACT_BYTES:
            raise ValueError("review artifact is not a bounded regular file")
        chunks: list[bytes] = []
        remaining = MAX_ARTIFACT_BYTES + 1
        while remaining:
            chunk = os.read(descriptor, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) != metadata.st_size or len(raw) > MAX_ARTIFACT_BYTES:
            raise ValueError("review artifact changed or exceeded size bound while reading")
        return raw
    finally:
        os.close(descriptor)


def _binding_map(bindings: Mapping[str, tuple[str, str]]) -> dict[str, dict[str, str]]:
    return {key: {"path": path, "sha256": digest} for key, (path, digest) in bindings.items()}


def _authenticate_bound_files(repo_root: Path, bindings: Mapping[str, tuple[str, str]]) -> None:
    for path, expected_digest in bindings.values():
        raw = _read_regular_beneath(repo_root, path)
        if hashlib.sha256(raw).hexdigest() != expected_digest:
            raise ValueError("independent review bound file differs")


def validate_review_bytes(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != REVIEW_SHA256:
        raise ValueError("independent review exact bytes differ")
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("independent review is not strict ASCII JSON") from exc

    if not isinstance(payload, dict) or set(payload) != TOP_KEYS:
        raise ValueError("independent review schema differs")
    identity = (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["status"])
    if identity != (
        "1.0",
        "stage4_strategic_foundation_disposition_v2_independent_review",
        "2026-08-08",
        "rejected_fail_closed_P1_findings",
    ):
        raise ValueError("independent review identity differs")
    if payload["reviewed_package"] != _binding_map(REVIEWED_PACKAGE):
        raise ValueError("independent review package bindings differ")
    if payload["bound_upstream_artifacts"] != _binding_map(UPSTREAM):
        raise ValueError("independent review upstream bindings differ")

    findings = payload["findings"]
    if not isinstance(findings, dict) or set(findings) != {
        "F01_detached_digest_allows_governance_identity_rebinding",
        "F02_upstream_review_hash_and_parse_are_not_one_authenticated_read",
        "F03_single_bit_verdict_checks_do_not_close_upstream_authority",
        "F04_disposition_does_not_bind_its_validator_or_tests",
        "F05_path_handling_is_not_descriptor_safe_or_availability_bounded",
    }:
        raise ValueError("independent review findings differ")
    severities = [finding.get("severity") for finding in findings.values() if isinstance(finding, dict)]
    if severities != ["P1", "P1", "P1", "P1", "P2"]:
        raise ValueError("independent review severity or finding shape differs")

    verdict = payload["verdict"]
    if not isinstance(verdict, dict) or set(verdict) != FALSE_AUTHORITIES | {"acceptance_rule_applied"}:
        raise ValueError("independent review verdict schema differs")
    if any(verdict[key] is not False for key in FALSE_AUTHORITIES):
        raise ValueError("independent review authority must remain false")
    if verdict["acceptance_rule_applied"] != "P1_findings_reject_exact_v2_and_keep_baseline_preregistration_development_closed":
        raise ValueError("independent review acceptance rule differs")

    _authenticate_bound_files(repo_root, REVIEWED_PACKAGE)
    _authenticate_bound_files(repo_root, UPSTREAM)
    return {
        "valid": True,
        "exact_package_accepted": False,
        "baseline_preregistration_development_authorized": False,
        "weights_authorized": False,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
        "p1_findings": 4,
        "p2_findings": 1,
    }


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    relative = path.resolve(strict=True).relative_to(repo_root.resolve(strict=True)).as_posix()
    raw = _read_regular_beneath(repo_root, relative)
    return validate_review_bytes(raw, repo_root=repo_root)
