"""Future private-execution capability mint, closed until a second accepted gate exists."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
GATE_REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v1-independent-review-2026-08-08.json"
OWNER_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-owner-acceptance-v1-2026-08-08.json"
EXPECTED_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
EXECUTION_CLAIM_PATH = REPO_ROOT / "docs/fund/stage4-private-access-execution-claim-v1.lock"
_MINT_SENTINEL = object()


class PrivateExecutionAuthorityError(ValueError):
    pass


@dataclass(frozen=True)
class PrivateExecutionAuthority:
    owner_acceptance_sha256: str
    gate_review_sha256: str
    execution_claim_sha256: str
    _sentinel: object


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateExecutionAuthorityError(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_gate_documents() -> tuple[str, str]:
    _require(GATE_REVIEW_PATH.is_file() and OWNER_ACCEPTANCE_PATH.is_file(), "accepted private access gate is absent")
    review_raw = GATE_REVIEW_PATH.read_bytes()
    acceptance_raw = OWNER_ACCEPTANCE_PATH.read_bytes()
    review = json.loads(review_raw.decode("ascii"))
    acceptance = json.loads(acceptance_raw.decode("ascii"))
    _require(review.get("artifact") == "stage4_private_access_gate_v1_independent_review", "private access review identity differs")
    _require(review.get("severity_counts", {}).get("P0") == 0 and review.get("severity_counts", {}).get("P1") == 0, "private access review has material findings")
    _require(review.get("verdict", {}).get("private_access_and_one_exact_execution_may_proceed") is True, "private access review does not open execution")
    _require(acceptance.get("artifact") == "stage4_private_access_owner_acceptance_v1" and acceptance.get("owner_response") == "accepted", "private access owner acceptance differs")
    for key in ("accepted_gate", "accepted_review"):
        binding = acceptance[key]
        _require(_sha(REPO_ROOT / binding["path"]) == binding["sha256"], "owner private-access binding differs")
    _require(acceptance["exact_private_input_SHA256"] == EXPECTED_INPUT_SHA256, "owner accepted input differs")
    scope = acceptance["accepted_scope"]
    _require(scope["one_exact_private_read_and_ten_candidate_nominal_execution"] is True, "owner did not accept exact execution")
    _require(scope["active_execution"] is False and scope["result_use_before_post_review"] is False and scope["trades"] is False, "owner private scope opened")
    for binding in acceptance["executable_files"].values():
        _require(_sha(REPO_ROOT / binding["path"]) == binding["sha256"], "accepted executable file differs")
    return hashlib.sha256(acceptance_raw).hexdigest(), hashlib.sha256(review_raw).hexdigest()


def mint_private_execution_authority() -> PrivateExecutionAuthority:
    acceptance_sha, review_sha = _validate_gate_documents()
    claim = (
        json.dumps(
            {
                "gate_review_SHA256": review_sha,
                "owner_acceptance_SHA256": acceptance_sha,
                "private_input_SHA256": EXPECTED_INPUT_SHA256,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        + "\n"
    ).encode("ascii")
    try:
        descriptor = os.open(
            EXECUTION_CLAIM_PATH,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0),
            0o600,
        )
    except FileExistsError as exc:
        raise PrivateExecutionAuthorityError("private execution gate has already been claimed") from exc
    try:
        view = memoryview(claim)
        while view:
            written = os.write(descriptor, view)
            _require(written > 0, "private execution claim write failed")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    directory = os.open(EXECUTION_CLAIM_PATH.parent, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return PrivateExecutionAuthority(acceptance_sha, review_sha, hashlib.sha256(claim).hexdigest(), _MINT_SENTINEL)


def validate_private_execution_authority(authority: PrivateExecutionAuthority) -> None:
    _require(type(authority) is PrivateExecutionAuthority and authority._sentinel is _MINT_SENTINEL, "private execution capability differs")
    acceptance_sha, review_sha = _validate_gate_documents()
    _require((authority.owner_acceptance_sha256, authority.gate_review_sha256) == (acceptance_sha, review_sha), "private execution capability is stale")
    _require(EXECUTION_CLAIM_PATH.is_file() and _sha(EXECUTION_CLAIM_PATH) == authority.execution_claim_sha256, "private execution claim differs")


__all__ = ["PrivateExecutionAuthority", "mint_private_execution_authority", "validate_private_execution_authority"]
