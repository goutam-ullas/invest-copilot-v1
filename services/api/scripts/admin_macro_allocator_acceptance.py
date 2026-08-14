"""Administrative CLI for signed, paper-only macro allocator acceptance."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from dotenv import load_dotenv
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from app.db import get_engine
from app.fund_policy.macro_state_acceptance import (
    _canonical_signed_message,
    load_strict_json,
    loads_strict_json,
    validate_allocator_acceptance_artifacts,
)
from app.migrations.runner import run_migrations


OWNER_PROFILE = "pilot_project_owner_personal_fund"
OWNER_IDENTITY = "contact@example.com"
PREFLIGHT_SHA256 = "fec0345e64f0bd48abb55e9f03023c4c63f232dc064554605fd97767af2ba48c"
EVIDENCE_DIGEST = "1e94ba2e40e663cd7c44628b37b994ffbba30a41b504c4f50b4e39e24b5a3226"
TRUST_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config/fund_execution/pilot_project_owner_macro_signing_trust.json"


def _canonical_bytes(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _write_new(path: Path, raw: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)


def _private_key(path: str) -> Ed25519PrivateKey:
    key_path = Path(path)
    metadata = key_path.lstat()
    if key_path.is_symlink() or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("private key must be a regular non-symlink file")
    if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600:
        raise ValueError("private key must be owner-controlled with mode 0600")
    fd = os.open(key_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        raw = os.read(fd, 33)
    finally:
        os.close(fd)
    if len(raw) != 32:
        raise ValueError("expected a 32-byte Ed25519 private key")
    return Ed25519PrivateKey.from_private_bytes(raw)


def _trust() -> dict:
    trust, _digest = load_strict_json(TRUST_CONFIG_PATH)
    if (
        trust.get("owner_profile_id") != OWNER_PROFILE
        or trust.get("owner", {}).get("identity") != OWNER_IDENTITY
        or trust.get("reviewed_preflight_sha256") != PREFLIGHT_SHA256
        or trust.get("frozen_evidence_digest") != EVIDENCE_DIGEST
    ):
        raise ValueError("pinned signing trust configuration is invalid")
    return trust


def _sign(payload: dict, key: Ed25519PrivateKey) -> dict:
    return {
        **payload,
        "signature": base64.b64encode(key.sign(_canonical_signed_message(payload))).decode("ascii"),
    }


def generate_key(args) -> None:
    key = Ed25519PrivateKey.generate()
    private_raw = key.private_bytes_raw()
    public_raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    _write_new(Path(args.private_key), private_raw, 0o600)
    _write_new(Path(args.public_key), base64.b64encode(public_raw), 0o644)
    print(json.dumps({"ok": True, "private_key": args.private_key, "public_key": args.public_key}))


def prepare(args) -> None:
    trust = _trust()
    if args.owner_profile != trust["owner_profile_id"]:
        raise ValueError("owner profile is not pinned by signing trust")
    accepted = datetime.fromisoformat(args.accepted_at.replace("Z", "+00:00"))
    if accepted.tzinfo is None or accepted.utcoffset() is None:
        raise ValueError("accepted-at must be timezone-aware")
    accepted = accepted.astimezone(timezone.utc)
    effective = date.fromisoformat(args.effective_from)
    if effective < accepted.date():
        raise ValueError("effective-from cannot precede acceptance date")
    with get_engine().connect() as conn:
        row = conn.execute(text(
            "SELECT asof_date, generated_at, content_hash, model_content_hash, input_manifest_hash, "
            "stdc_phase, ltdc_json FROM macro_cycle_state WHERE region=:region "
            "AND governance_status='research_candidate_unaccepted' "
            "ORDER BY asof_date DESC, generated_at DESC, created_at DESC, id DESC LIMIT 1"
        ), {"region": args.region}).fetchone()
        if not row:
            raise ValueError("no unaccepted macro state is available")
        asof = str(row[0])[:10]
        if (datetime.now(timezone.utc).date() - date.fromisoformat(asof)).days > 7:
            raise ValueError("latest macro state is stale")
        ltdc = loads_strict_json(row[6]) if isinstance(row[6], (str, bytes)) else row[6]
        cpi = conn.execute(text(
            "SELECT value FROM macro_country_series WHERE region=:region AND source='bis' "
            "AND series_id='cpi_yoy' AND date<=:asof AND published_at<=:asof "
            "ORDER BY date DESC LIMIT 12"
        ), {"region": args.region, "asof": asof}).fetchall()
    generated = row[1].isoformat() if hasattr(row[1], "isoformat") else str(row[1])
    accepted_iso = accepted.isoformat()
    payload = {
        "schema_version": "1.0",
        "owner_profile_id": args.owner_profile,
        "region": args.region,
        "state_content_hash": str(row[2]),
        "model_content_hash": str(row[3]),
        "input_manifest_hash": str(row[4]),
        "asof_date": asof,
        "generated_at": generated,
        "accepted_at": accepted_iso,
        "acceptance_created_at": accepted_iso,
        "effective_from_anchor": effective.isoformat(),
        "stdc_phase": row[5],
        "ewi_hedge_pressure_monitor": (ltdc or {}).get("ewi_hedge_pressure_monitor"),
        "sustained_inflation": len(cpi) == 12 and all(float(item[0]) > 3.0 for item in cpi),
    }
    _write_new(Path(args.output), _canonical_bytes(payload), 0o644)
    print(json.dumps({"ok": True, "payload_hash": hashlib.sha256(_canonical_bytes(payload)).hexdigest()}))


def sign_review(args) -> None:
    trust = _trust()
    payload, payload_hash = load_strict_json(Path(args.payload))
    reviewed_at = datetime.now(timezone.utc).isoformat()
    if datetime.fromisoformat(reviewed_at) > datetime.fromisoformat(payload["accepted_at"]):
        raise ValueError("scheduled acceptance is not after review")
    review = _sign({
        "schema_version": "1.0",
        "artifact": "dalio_macro_engine_allocator_independent_review",
        "owner_profile_id": payload["owner_profile_id"],
        "reviewed_preflight_sha256": PREFLIGHT_SHA256,
        "frozen_evidence_digest": EVIDENCE_DIGEST,
        "allocator_payload_hash": payload_hash,
        "reviewer": {"type": "process_separated_codex_reviewer",
                     "identity": trust["reviewer"]["identity"],
                     "key_id": trust["reviewer"]["key_id"],
                     "process_session_id": args.process_session_id},
        "reviewed_at": reviewed_at,
        "finding_counts": {"p0": 0, "p1": 0, "p2": 0, "p3": 0},
        "final_disposition": "accepted_no_remaining_p0_p1_p2_findings",
        "authority": {"stage_3_accepted": False, "historical_pit_authorized": False,
                      "candidate_admission_authorized": False, "capital_deployment_authorized": False,
                      "orders_authorized": False, "trades_authorized": False},
    }, _private_key(args.private_key))
    _write_new(Path(args.output), _canonical_bytes(review), 0o644)
    print(json.dumps({"ok": True, "review_sha256": hashlib.sha256(_canonical_bytes(review)).hexdigest()}))


def sign_owner(args) -> None:
    trust = _trust()
    payload, payload_hash = load_strict_json(Path(args.payload))
    review, review_hash = load_strict_json(Path(args.review))
    if review.get("allocator_payload_hash") != payload_hash:
        raise ValueError("review does not bind payload")
    if review.get("final_disposition") != "accepted_no_remaining_p0_p1_p2_findings":
        raise ValueError("review is not clean")
    owner = _sign({
        "schema_version": "1.0", "artifact": "macro_state_allocator_owner_acceptance",
        "owner_profile_id": payload["owner_profile_id"], "decision": "accepted_for_paper_allocator",
        "allocator_payload_hash": payload_hash, "independent_review_sha256": review_hash,
        "accepted_at": payload["accepted_at"], "acceptance_created_at": payload["acceptance_created_at"],
        "effective_from_anchor": payload["effective_from_anchor"],
        "signer": {"identity": trust["owner"]["identity"], "key_id": trust["owner"]["key_id"]},
        "authority": {"paper_allocator_authorized": True, "stage_3_accepted": False,
                      "historical_pit_authorized": False, "candidate_admission_authorized": False,
                      "capital_deployment_authorized": False, "orders_authorized": False,
                      "trades_authorized": False},
    }, _private_key(args.private_key))
    _write_new(Path(args.output), _canonical_bytes(owner), 0o644)
    print(json.dumps({"ok": True, "owner_sha256": hashlib.sha256(_canonical_bytes(owner)).hexdigest()}))


def install(args) -> None:
    trust = _trust()
    payload, payload_hash = load_strict_json(Path(args.payload))
    _review, review_hash = load_strict_json(Path(args.review))
    _owner, owner_hash = load_strict_json(Path(args.owner))
    reviewer_public = trust["reviewer"]["ed25519_public_key_b64"]
    owner_public = trust["owner"]["ed25519_public_key_b64"]
    if payload.get("owner_profile_id") != trust["owner_profile_id"]:
        raise ValueError("payload owner does not match pinned signing trust")
    expected_bindings = {
        "FUND_MACRO_STATE_INDEPENDENT_REVIEW_PATH": str(Path(args.review).resolve()),
        "FUND_MACRO_STATE_OWNER_ACCEPTANCE_PATH": str(Path(args.owner).resolve()),
        "FUND_MACRO_STATE_REVIEWER_PUBLIC_KEY_B64": reviewer_public,
        "FUND_MACRO_STATE_OWNER_PUBLIC_KEY_B64": owner_public,
        "FUND_MACRO_STATE_REVIEWER_KEY_ID": trust["reviewer"]["key_id"],
        "FUND_MACRO_STATE_OWNER_KEY_ID": trust["owner"]["key_id"],
        "FUND_MACRO_STATE_REVIEWER_IDENTITY": trust["reviewer"]["identity"],
        "FUND_MACRO_STATE_OWNER_IDENTITY": trust["owner"]["identity"],
        "FUND_MACRO_STATE_PREFLIGHT_SHA256": PREFLIGHT_SHA256,
        "FUND_MACRO_STATE_FROZEN_EVIDENCE_DIGEST": EVIDENCE_DIGEST,
    }
    if any(os.getenv(key) != value for key, value in expected_bindings.items()):
        raise ValueError("runtime trust bindings must be pre-provisioned before installation")
    valid = validate_allocator_acceptance_artifacts(
        owner_profile_id=payload["owner_profile_id"], allocator_payload_hash=payload_hash,
        independent_review_sha256=review_hash, owner_acceptance_sha256=owner_hash,
        accepted_at=payload["accepted_at"], acceptance_created_at=payload["acceptance_created_at"],
        effective_from_anchor=payload["effective_from_anchor"], review_path=args.review,
        owner_acceptance_path=args.owner, reviewer_public_key_b64=reviewer_public,
        owner_public_key_b64=owner_public, reviewer_key_id=trust["reviewer"]["key_id"],
        owner_key_id=trust["owner"]["key_id"], reviewer_identity=trust["reviewer"]["identity"],
        owner_identity=trust["owner"]["identity"], reviewed_preflight_sha256=PREFLIGHT_SHA256,
        frozen_evidence_digest=EVIDENCE_DIGEST,
    )
    if not valid:
        raise ValueError("signed acceptance chain is invalid or not yet effective")
    run_migrations()
    with get_engine().begin() as conn:
        existing = conn.execute(text(
            "SELECT region, state_content_hash, model_content_hash, input_manifest_hash, "
            "independent_review_sha256, owner_acceptance_sha256, status, accepted_at, created_at, "
            "allocator_payload_json, allocator_payload_hash "
            "FROM macro_cycle_state_acceptance WHERE owner_profile_id=:owner "
            "AND state_content_hash=:state"
        ), {"owner": payload["owner_profile_id"], "state": payload["state_content_hash"]}).fetchone()
        if existing:
            source_status = conn.execute(text(
                "SELECT governance_status FROM macro_cycle_state WHERE region=:region "
                "AND content_hash=:state AND model_content_hash=:model AND input_manifest_hash=:inputs"
            ), {"region": payload["region"], "state": payload["state_content_hash"],
                "model": payload["model_content_hash"], "inputs": payload["input_manifest_hash"]}).scalar()
            existing_payload = existing[9] if isinstance(existing[9], str) else json.dumps(existing[9])
            exact = (
                str(existing[0]) == payload["region"]
                and str(existing[1]) == payload["state_content_hash"]
                and str(existing[2]) == payload["model_content_hash"]
                and str(existing[3]) == payload["input_manifest_hash"]
                and str(existing[4]) == review_hash
                and str(existing[5]) == owner_hash
                and str(existing[6]) == "accepted_for_paper_allocator"
                and datetime.fromisoformat(str(existing[7]).replace("Z", "+00:00"))
                    == datetime.fromisoformat(payload["accepted_at"])
                and datetime.fromisoformat(str(existing[8]).replace("Z", "+00:00"))
                    == datetime.fromisoformat(payload["acceptance_created_at"])
                and loads_strict_json(existing_payload) == payload
                and str(existing[10]) == payload_hash
                and source_status == "accepted"
            )
            if not exact:
                raise ValueError("existing acceptance is not the exact canonical signed chain")
            print(json.dumps({"ok": True, "already_installed": True, "paper_allocator_only": True}))
            return
        latest = conn.execute(text(
            "SELECT content_hash FROM macro_cycle_state WHERE region=:region "
            "AND governance_status='research_candidate_unaccepted' "
            "ORDER BY asof_date DESC, generated_at DESC, created_at DESC, id DESC LIMIT 1"
        ), {"region": payload["region"]}).scalar()
        if str(latest) != payload["state_content_hash"]:
            raise ValueError("payload no longer binds the deterministic latest unaccepted state")
        result = conn.execute(text(
            "UPDATE macro_cycle_state SET governance_status='accepted' WHERE region=:region "
            "AND content_hash=:state AND model_content_hash=:model AND input_manifest_hash=:inputs "
            "AND governance_status='research_candidate_unaccepted'"
        ), {"region": payload["region"], "state": payload["state_content_hash"],
            "model": payload["model_content_hash"], "inputs": payload["input_manifest_hash"]})
        if result.rowcount != 1:
            raise ValueError("exact unaccepted source state was not found")
        conn.execute(text(
            "INSERT INTO macro_cycle_state_acceptance (owner_profile_id, region, state_content_hash, "
            "model_content_hash, input_manifest_hash, independent_review_sha256, owner_acceptance_sha256, "
            "status, accepted_at, created_at, allocator_payload_json, allocator_payload_hash) VALUES "
            "(:owner,:region,:state,:model,:inputs,:review,:acceptance,'accepted_for_paper_allocator',"
            ":accepted,:created,:payload,:payload_hash)"
        ), {"owner": payload["owner_profile_id"], "region": payload["region"],
            "state": payload["state_content_hash"], "model": payload["model_content_hash"],
            "inputs": payload["input_manifest_hash"], "review": review_hash, "acceptance": owner_hash,
            "accepted": payload["accepted_at"], "created": payload["acceptance_created_at"],
            "payload": _canonical_bytes(payload).decode(), "payload_hash": payload_hash})
    print(json.dumps({"ok": True, "payload_hash": payload_hash, "paper_allocator_only": True}))


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    key = sub.add_parser("generate-key")
    key.add_argument("--private-key", required=True); key.add_argument("--public-key", required=True)
    key.set_defaults(func=generate_key)
    prep = sub.add_parser("prepare")
    prep.add_argument("--output", required=True); prep.add_argument("--accepted-at", required=True)
    prep.add_argument("--effective-from", required=True); prep.add_argument("--region", default="us")
    prep.add_argument("--owner-profile", default=OWNER_PROFILE); prep.set_defaults(func=prepare)
    review = sub.add_parser("sign-review")
    for name in ("payload", "private-key", "process-session-id", "output"):
        review.add_argument(f"--{name}", required=True)
    review.set_defaults(func=sign_review)
    owner = sub.add_parser("sign-owner")
    for name in ("payload", "review", "private-key", "output"):
        owner.add_argument(f"--{name}", required=True)
    owner.set_defaults(func=sign_owner)
    install_p = sub.add_parser("install")
    for name in ("payload", "review", "owner"):
        install_p.add_argument(f"--{name}", required=True)
    install_p.set_defaults(func=install)
    args = parser.parse_args(); args.func(args)


if __name__ == "__main__":
    main()
