"""Signed, nonce-bound permit validation with no private-data access."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


REPO_ROOT = Path(os.environ.get("FUND_PRIVATE_REPO_ROOT", Path(__file__).resolve().parents[4])).resolve()
TRUST_PATH = REPO_ROOT / "services/api/config/fund_execution/pilot_project_owner_macro_signing_trust.json"
GATE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v5-2026-08-08.json"
REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v5-independent-review-2026-08-08.json"
ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-owner-acceptance-v5-2026-08-08.json"
EXPECTED_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
EXPECTED_TRUST_SHA256 = "03a4473353e43d0d632602508a39d2f23aeb4d35a305852bf880f16077aade67"
EXPECTED_EXECUTABLE_KEYS = {
    "permit_validator",
    "launcher",
    "isolated_worker",
    "exact_preimage_parser",
    "neutral_candidate_kernel",
    "private_result_schema",
    "public_receipt_schema",
    "dependency_specification",
    "runtime_package",
}
EXPECTED_EXECUTABLE_PATHS = {
    "permit_validator": "services/api/app/fund_policy/private_execution_permit_v5.py",
    "launcher": "services/api/app/fund_policy/private_ten_candidate_launcher_v5.py",
    "isolated_worker": "services/api/app/fund_policy/private_ten_candidate_worker_v5.py",
    "exact_preimage_parser": "services/api/app/fund_policy/private_evidence_parser_v5.py",
    "neutral_candidate_kernel": "services/api/app/fund_policy/lower_data_ten_candidate_kernel_v5_neutral.py",
    "private_result_schema": "docs/fund/schemas/stage4-ten-candidate-private-result-v5.schema.json",
    "public_receipt_schema": "docs/fund/schemas/stage4-ten-candidate-public-receipt-v5.schema.json",
    "dependency_specification": "services/api/requirements.txt",
    "runtime_package": "services/api/private-runtime/stage4-private-executor-v5.pyz",
}


class PrivateExecutionPermitV3Error(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PrivateExecutionPermitV3Error(message)


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _read_regular(path: Path) -> tuple[bytes, str]:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise PrivateExecutionPermitV3Error(f"required signed permit artifact is absent: {path.name}") from exc
    try:
        metadata = os.fstat(descriptor)
        _require(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= 2_000_000, "permit artifact descriptor differs")
        chunks = []
        remaining = metadata.st_size + 1
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        _require(len(raw) == metadata.st_size, "permit artifact changed during read")
    finally:
        os.close(descriptor)
    return raw, hashlib.sha256(raw).hexdigest()


def _read_json(path: Path) -> tuple[dict[str, Any], bytes, str]:
    raw, digest = _read_regular(path)
    try:
        payload = json.loads(raw.decode("ascii"), object_pairs_hook=_strict_object, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise PrivateExecutionPermitV3Error("strict ASCII permit JSON required") from exc
    _require(isinstance(payload, dict), "permit JSON root differs")
    return payload, raw, digest


def _relative_path(value: Any) -> Path:
    _require(isinstance(value, str), "binding path differs")
    relative = PurePosixPath(value)
    _require(not relative.is_absolute() and ".." not in relative.parts and "." not in relative.parts, "binding path is not canonical relative")
    return REPO_ROOT.joinpath(*relative.parts)


def _binding(binding: Any, *, exact_path: Path | None = None) -> tuple[Path, str]:
    _require(isinstance(binding, dict) and set(binding) == {"path", "sha256"}, "binding shape differs")
    path = _relative_path(binding["path"])
    if exact_path is not None:
        _require(path == exact_path, "binding path differs")
    _raw, digest = _read_regular(path)
    _require(digest == binding["sha256"], "binding digest differs")
    return path, digest


def _canonical_unsigned(payload: Mapping[str, Any]) -> bytes:
    return json.dumps({key: value for key, value in payload.items() if key != "signature"}, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _verify_signature(payload: Mapping[str, Any], public_key_b64: str) -> None:
    try:
        public_key = base64.b64decode(public_key_b64, validate=True)
        signature = base64.b64decode(payload["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, _canonical_unsigned(payload))
    except (KeyError, TypeError, ValueError, InvalidSignature) as exc:
        raise PrivateExecutionPermitV3Error("signed permit signature differs") from exc


def validate_signed_execution_permit(nonce: bytes) -> dict[str, Any]:
    _require(type(nonce) is bytes and len(nonce) == 32, "owner execution nonce must be exactly 32 bytes")
    trust, _trust_raw, trust_sha = _read_json(TRUST_PATH)
    gate, _gate_raw, gate_sha = _read_json(GATE_PATH)
    review, _review_raw, review_sha = _read_json(REVIEW_PATH)
    acceptance, _acceptance_raw, acceptance_sha = _read_json(ACCEPTANCE_PATH)

    _require(trust_sha == EXPECTED_TRUST_SHA256 and trust.get("owner_profile_id") == "pilot_project_owner_personal_fund", "pinned signing trust differs")
    _require(gate.get("artifact") == "stage4_private_access_gate_v5", "gate identity differs")
    _require(review.get("artifact") == "stage4_private_access_gate_v5_independent_review", "review identity differs")
    _require(acceptance.get("artifact") == "stage4_private_access_owner_acceptance_v5", "acceptance identity differs")
    _require(set(gate) == {"artifact", "signing_trust_SHA256", "executable_files", "accepted_executor_construction", "accepted_executor_construction_review"}, "gate fields differ")
    _require(set(review) == {"artifact", "reviewer", "severity_counts", "verdict", "reviewed_gate", "accepted_executor_construction", "accepted_executor_construction_review", "signature"}, "review fields differ")
    _require(set(acceptance) == {"artifact", "decision", "signer", "accepted_gate", "accepted_review", "execution_nonce_SHA256", "exact_private_input_SHA256", "executable_files", "accepted_scope", "signature"}, "acceptance fields differ")
    _verify_signature(review, trust["reviewer"]["ed25519_public_key_b64"])
    _verify_signature(acceptance, trust["owner"]["ed25519_public_key_b64"])
    _require(review.get("reviewer") == {"identity": trust["reviewer"]["identity"], "key_id": trust["reviewer"]["key_id"]}, "reviewer identity differs")
    _require(acceptance.get("signer") == {"identity": trust["owner"]["identity"], "key_id": trust["owner"]["key_id"]}, "owner signer differs")
    _require(review.get("severity_counts", {}).get("P0") == 0 and review.get("severity_counts", {}).get("P1") == 0, "signed review has material findings")
    _require(review.get("verdict") == {"one_exact_private_execution_may_proceed": True, "result_use_may_proceed": False, "selection_or_Pareto_may_proceed": False, "allocation_capital_orders_or_trades_may_proceed": False}, "signed review verdict differs")
    _require(acceptance.get("decision") == "accepted_one_exact_private_execution", "signed owner decision differs")
    _require(hashlib.sha256(nonce).hexdigest() == acceptance.get("execution_nonce_SHA256"), "owner execution nonce differs")
    _require(acceptance.get("exact_private_input_SHA256") == EXPECTED_INPUT_SHA256, "accepted input differs")

    _binding(review.get("reviewed_gate"), exact_path=GATE_PATH)
    _require(review["reviewed_gate"]["sha256"] == gate_sha, "review gate hash differs")
    _binding(acceptance.get("accepted_gate"), exact_path=GATE_PATH)
    _binding(acceptance.get("accepted_review"), exact_path=REVIEW_PATH)
    _require(acceptance["accepted_gate"]["sha256"] == gate_sha and acceptance["accepted_review"]["sha256"] == review_sha, "owner gate binding differs")
    _require(gate.get("signing_trust_SHA256") == trust_sha, "gate signing trust differs")

    files = gate.get("executable_files")
    _require(isinstance(files, dict) and set(files) == EXPECTED_EXECUTABLE_KEYS, "executable set differs")
    _require(acceptance.get("executable_files") == files, "owner executable binding differs")
    for key, binding in files.items():
        _require(binding.get("path") == EXPECTED_EXECUTABLE_PATHS[key], "executable path differs")
        _binding(binding, exact_path=REPO_ROOT / EXPECTED_EXECUTABLE_PATHS[key])
    construction_path, construction_sha = _binding(gate.get("accepted_executor_construction"))
    construction_review_path, construction_review_sha = _binding(gate.get("accepted_executor_construction_review"))
    _require(review.get("accepted_executor_construction") == {"path": str(construction_path.relative_to(REPO_ROOT)), "sha256": construction_sha}, "review construction binding differs")
    _require(review.get("accepted_executor_construction_review") == {"path": str(construction_review_path.relative_to(REPO_ROOT)), "sha256": construction_review_sha}, "review construction-review binding differs")
    construction_review, _raw, _sha = _read_json(construction_review_path)
    _require(construction_review.get("verdict", {}).get("executor_construction_accepted") is True, "executor construction is not accepted")
    scope = acceptance.get("accepted_scope")
    _require(scope == {
        "one_exact_private_read_and_ten_candidate_nominal_execution": True,
        "quarantined_private_result_and_hash_only_public_receipt": True,
        "post_execution_independent_review_required": True,
        "result_use_before_post_review": False,
        "candidate_selection_or_Pareto": False,
        "allocation_capital_orders_or_trades": False,
    }, "signed owner scope differs")
    return {
        "gate_sha256": gate_sha,
        "review_sha256": review_sha,
        "acceptance_sha256": acceptance_sha,
        "execution_nonce_sha256": hashlib.sha256(nonce).hexdigest(),
        "executable_files": files,
    }


__all__ = ["validate_signed_execution_permit"]
