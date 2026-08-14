"""Signed external trust-root validation for paper-only macro acceptance."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import stat
import string
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


MAX_ARTIFACT_BYTES = 1_048_576
MAX_CLOCK_SKEW = timedelta(minutes=5)
REVIEW_AUTHORITY_KEYS = {
    "stage_3_accepted",
    "historical_pit_authorized",
    "candidate_admission_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}
OWNER_AUTHORITY_KEYS = REVIEW_AUTHORITY_KEYS | {"paper_allocator_authorized"}


def is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in string.hexdigits for char in value)
    )


def _reject_constant(value: str):
    raise ValueError(f"non-finite JSON constant: {value}")


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def loads_strict_json(raw: str | bytes) -> dict[str, Any]:
    parsed = json.loads(
        raw,
        object_pairs_hook=_strict_object,
        parse_constant=_reject_constant,
    )
    if not isinstance(parsed, dict):
        raise ValueError("acceptance artifact must be a JSON object")
    return parsed


def _read_regular_file(path: Path) -> bytes:
    if not path.is_absolute():
        raise ValueError("artifact path must be absolute")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        metadata = os.fstat(fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("artifact must be a regular file")
        if metadata.st_size > MAX_ARTIFACT_BYTES:
            raise ValueError("artifact exceeds maximum size")
        chunks: list[bytes] = []
        remaining = MAX_ARTIFACT_BYTES + 1
        while remaining:
            chunk = os.read(fd, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) > MAX_ARTIFACT_BYTES:
            raise ValueError("artifact exceeds maximum size")
        return raw
    finally:
        os.close(fd)


def load_strict_json(path: Path) -> tuple[dict[str, Any], str]:
    raw = _read_regular_file(path)
    return loads_strict_json(raw), hashlib.sha256(raw).hexdigest()


def _canonical_signed_message(artifact: dict[str, Any]) -> bytes:
    unsigned = {key: value for key, value in artifact.items() if key != "signature"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _valid_signature(artifact: dict[str, Any], public_key_b64: str) -> bool:
    try:
        public_key = base64.b64decode(public_key_b64, validate=True)
        signature = base64.b64decode(artifact["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            signature, _canonical_signed_message(artifact)
        )
        return True
    except (KeyError, TypeError, ValueError, binascii.Error, InvalidSignature):
        return False


def _utc_timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return parsed.astimezone(timezone.utc)


def validate_allocator_acceptance_artifacts(
    *,
    owner_profile_id: str,
    allocator_payload_hash: str,
    independent_review_sha256: str,
    owner_acceptance_sha256: str,
    accepted_at: str,
    acceptance_created_at: str,
    effective_from_anchor: str,
    review_path: str | None = None,
    owner_acceptance_path: str | None = None,
    reviewer_public_key_b64: str | None = None,
    owner_public_key_b64: str | None = None,
    reviewer_key_id: str | None = None,
    owner_key_id: str | None = None,
    reviewer_identity: str | None = None,
    owner_identity: str | None = None,
    reviewed_preflight_sha256: str | None = None,
    frozen_evidence_digest: str | None = None,
    now_utc: datetime | None = None,
) -> bool:
    config = {
        "review_path": review_path or os.getenv("FUND_MACRO_STATE_INDEPENDENT_REVIEW_PATH"),
        "owner_path": owner_acceptance_path or os.getenv("FUND_MACRO_STATE_OWNER_ACCEPTANCE_PATH"),
        "reviewer_key": reviewer_public_key_b64 or os.getenv("FUND_MACRO_STATE_REVIEWER_PUBLIC_KEY_B64"),
        "owner_key": owner_public_key_b64 or os.getenv("FUND_MACRO_STATE_OWNER_PUBLIC_KEY_B64"),
        "reviewer_key_id": reviewer_key_id or os.getenv("FUND_MACRO_STATE_REVIEWER_KEY_ID"),
        "owner_key_id": owner_key_id or os.getenv("FUND_MACRO_STATE_OWNER_KEY_ID"),
        "reviewer_identity": reviewer_identity or os.getenv("FUND_MACRO_STATE_REVIEWER_IDENTITY"),
        "owner_identity": owner_identity or os.getenv("FUND_MACRO_STATE_OWNER_IDENTITY"),
        "preflight": reviewed_preflight_sha256 or os.getenv("FUND_MACRO_STATE_PREFLIGHT_SHA256"),
        "evidence": frozen_evidence_digest or os.getenv("FUND_MACRO_STATE_FROZEN_EVIDENCE_DIGEST"),
    }
    if not all(config.values()) or not all(is_sha256(value) for value in (
        allocator_payload_hash,
        independent_review_sha256,
        owner_acceptance_sha256,
        config["preflight"],
        config["evidence"],
    )):
        return False
    try:
        review, review_hash = load_strict_json(Path(str(config["review_path"])))
        owner, owner_hash = load_strict_json(Path(str(config["owner_path"])))
        accepted_instant = _utc_timestamp(accepted_at)
        created_instant = _utc_timestamp(acceptance_created_at)
        effective_date = date.fromisoformat(effective_from_anchor)
        reviewed_instant = _utc_timestamp(review.get("reviewed_at"))
        current_instant = now_utc or datetime.now(timezone.utc)
        if current_instant.tzinfo is None or current_instant.utcoffset() is None:
            return False
        current_instant = current_instant.astimezone(timezone.utc)
    except Exception:
        return False
    if (
        review_hash != independent_review_sha256
        or owner_hash != owner_acceptance_sha256
        or not reviewed_instant <= accepted_instant <= created_instant <= current_instant + MAX_CLOCK_SKEW
        or effective_date < accepted_instant.date()
    ):
        return False

    review_keys = {
        "schema_version", "artifact", "owner_profile_id", "reviewed_preflight_sha256",
        "frozen_evidence_digest", "allocator_payload_hash", "reviewer", "reviewed_at",
        "finding_counts", "final_disposition", "authority", "signature",
    }
    reviewer = review.get("reviewer")
    counts = review.get("finding_counts")
    review_authority = review.get("authority")
    if not (
        set(review) == review_keys
        and review.get("schema_version") == "1.0"
        and review.get("artifact") == "dalio_macro_engine_allocator_independent_review"
        and review.get("owner_profile_id") == owner_profile_id
        and review.get("reviewed_preflight_sha256") == config["preflight"]
        and review.get("frozen_evidence_digest") == config["evidence"]
        and review.get("allocator_payload_hash") == allocator_payload_hash
        and review.get("final_disposition") == "accepted_no_remaining_p0_p1_p2_findings"
        and isinstance(reviewer, dict)
        and set(reviewer) == {"type", "identity", "key_id", "process_session_id"}
        and reviewer.get("type") == "process_separated_codex_reviewer"
        and reviewer.get("identity") == config["reviewer_identity"]
        and reviewer.get("key_id") == config["reviewer_key_id"]
        and isinstance(reviewer.get("process_session_id"), str)
        and bool(reviewer["process_session_id"].strip())
        and isinstance(counts, dict)
        and set(counts) == {"p0", "p1", "p2", "p3"}
        and all(isinstance(counts[key], int) and not isinstance(counts[key], bool) for key in counts)
        and all(counts[key] == 0 for key in ("p0", "p1", "p2"))
        and isinstance(review_authority, dict)
        and set(review_authority) == REVIEW_AUTHORITY_KEYS
        and all(review_authority[key] is False for key in REVIEW_AUTHORITY_KEYS)
        and _valid_signature(review, str(config["reviewer_key"]))
    ):
        return False

    owner_keys = {
        "schema_version", "artifact", "owner_profile_id", "decision",
        "allocator_payload_hash", "independent_review_sha256", "accepted_at",
        "acceptance_created_at", "effective_from_anchor", "signer", "authority", "signature",
    }
    signer = owner.get("signer")
    authority = owner.get("authority")
    return bool(
        set(owner) == owner_keys
        and owner.get("schema_version") == "1.0"
        and owner.get("artifact") == "macro_state_allocator_owner_acceptance"
        and owner.get("owner_profile_id") == owner_profile_id
        and owner.get("decision") == "accepted_for_paper_allocator"
        and owner.get("allocator_payload_hash") == allocator_payload_hash
        and owner.get("independent_review_sha256") == independent_review_sha256
        and owner.get("accepted_at") == accepted_at
        and owner.get("acceptance_created_at") == acceptance_created_at
        and owner.get("effective_from_anchor") == effective_from_anchor
        and isinstance(signer, dict)
        and set(signer) == {"identity", "key_id"}
        and signer.get("identity") == config["owner_identity"]
        and signer.get("key_id") == config["owner_key_id"]
        and isinstance(authority, dict)
        and set(authority) == OWNER_AUTHORITY_KEYS
        and authority.get("paper_allocator_authorized") is True
        and all(authority[key] is False for key in REVIEW_AUTHORITY_KEYS)
        and _valid_signature(owner, str(config["owner_key"]))
    )
