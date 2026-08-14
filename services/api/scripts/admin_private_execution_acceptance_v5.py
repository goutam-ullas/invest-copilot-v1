"""Create the signed V5 review and nonce-bound owner acceptance without executing it."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


REPO_ROOT = Path(__file__).resolve().parents[3]
TRUST_PATH = REPO_ROOT / "services/api/config/fund_execution/pilot_project_owner_macro_signing_trust.json"
GATE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v5-2026-08-08.json"
UNSIGNED_REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v5-independent-review-2026-08-08.unsigned.json"
SIGNED_REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v5-independent-review-2026-08-08.json"
OWNER_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage4-private-access-owner-acceptance-v5-2026-08-08.json"
EXPECTED_SUPPORTING_REVIEW_SHA256 = "2f204f966b5417350900c747e2ca6a8362922da165815838cac8bae12ba211ae"
SUPPORTING_REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-access-gate-v5-pre-signature-independent-review-2026-08-08.json"
EXPECTED_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def read_json(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    payload = json.loads(raw.decode("ascii"))
    if not isinstance(payload, dict):
        raise ValueError(f"object required: {path.name}")
    return payload, hashlib.sha256(raw).hexdigest()


def private_key(path: Path) -> Ed25519PrivateKey:
    metadata = path.lstat()
    if path.is_symlink() or not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600:
        raise ValueError("private key must be an owner-controlled 0600 regular file")
    raw = path.read_bytes()
    if len(raw) != 32:
        raise ValueError("private key must contain exactly 32 bytes")
    return Ed25519PrivateKey.from_private_bytes(raw)


def write_new(path: Path, payload: dict, mode: int = 0o644) -> str:
    raw = canonical(payload) + b"\n"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        os.write(descriptor, raw)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return hashlib.sha256(raw).hexdigest()


def sign_review(key_path: Path, output: Path = SIGNED_REVIEW_PATH) -> str:
    trust, _ = read_json(TRUST_PATH)
    payload, _ = read_json(UNSIGNED_REVIEW_PATH)
    gate, gate_sha = read_json(GATE_PATH)
    _support, support_sha = read_json(SUPPORTING_REVIEW_PATH)
    if support_sha != EXPECTED_SUPPORTING_REVIEW_SHA256 or gate_sha != payload.get("reviewed_gate", {}).get("sha256"):
        raise ValueError("review evidence binding differs")
    if payload.get("accepted_executor_construction") != gate.get("accepted_executor_construction") or payload.get("accepted_executor_construction_review") != gate.get("accepted_executor_construction_review"):
        raise ValueError("construction binding differs")
    key = private_key(key_path)
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii")
    if public != trust["reviewer"]["ed25519_public_key_b64"]:
        raise ValueError("reviewer private key does not match pinned trust")
    signed = {**payload, "signature": base64.b64encode(key.sign(canonical(payload))).decode("ascii")}
    return write_new(output, signed)


def create_nonce(output: Path) -> str:
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    raw = os.urandom(32)
    try:
        os.write(descriptor, raw)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return hashlib.sha256(raw).hexdigest()


def sign_owner(key_path: Path, nonce_path: Path, output: Path = OWNER_ACCEPTANCE_PATH) -> str:
    trust, _ = read_json(TRUST_PATH)
    gate, gate_sha = read_json(GATE_PATH)
    review, review_sha = read_json(SIGNED_REVIEW_PATH)
    reviewer_public = Ed25519PublicKey.from_public_bytes(base64.b64decode(trust["reviewer"]["ed25519_public_key_b64"], validate=True))
    signature = base64.b64decode(review["signature"], validate=True)
    reviewer_public.verify(signature, canonical({key: value for key, value in review.items() if key != "signature"}))
    nonce = nonce_path.read_bytes()
    if len(nonce) != 32 or stat.S_IMODE(nonce_path.stat().st_mode) != 0o600:
        raise ValueError("owner nonce must be a 32-byte mode-0600 file")
    key = private_key(key_path)
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii")
    if public != trust["owner"]["ed25519_public_key_b64"]:
        raise ValueError("owner private key does not match pinned trust")
    payload = {
        "artifact": "stage4_private_access_owner_acceptance_v5",
        "decision": "accepted_one_exact_private_execution",
        "signer": {"identity": trust["owner"]["identity"], "key_id": trust["owner"]["key_id"]},
        "accepted_gate": {"path": str(GATE_PATH.relative_to(REPO_ROOT)), "sha256": gate_sha},
        "accepted_review": {"path": str(SIGNED_REVIEW_PATH.relative_to(REPO_ROOT)), "sha256": review_sha},
        "execution_nonce_SHA256": hashlib.sha256(nonce).hexdigest(),
        "exact_private_input_SHA256": EXPECTED_INPUT_SHA256,
        "executable_files": gate["executable_files"],
        "accepted_scope": {
            "one_exact_private_read_and_ten_candidate_nominal_execution": True,
            "quarantined_private_result_and_hash_only_public_receipt": True,
            "post_execution_independent_review_required": True,
            "result_use_before_post_review": False,
            "candidate_selection_or_Pareto": False,
            "allocation_capital_orders_or_trades": False,
        },
    }
    signed = {**payload, "signature": base64.b64encode(key.sign(canonical(payload))).decode("ascii")}
    return write_new(output, signed)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    review = sub.add_parser("sign-review")
    review.add_argument("--private-key", type=Path, required=True)
    nonce = sub.add_parser("create-nonce")
    nonce.add_argument("--output", type=Path, required=True)
    owner = sub.add_parser("sign-owner")
    owner.add_argument("--private-key", type=Path, required=True)
    owner.add_argument("--nonce", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "sign-review":
        digest = sign_review(args.private_key)
    elif args.command == "create-nonce":
        digest = create_nonce(args.output)
    else:
        digest = sign_owner(args.private_key, args.nonce)
    print(json.dumps({"ok": True, "sha256": digest}))


if __name__ == "__main__":
    main()
