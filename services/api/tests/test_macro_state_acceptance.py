"""Fail-closed tests for signed external macro-state acceptance artifacts."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.fund_policy.macro_state_acceptance import (
    MAX_ARTIFACT_BYTES,
    is_sha256,
    loads_strict_json,
    validate_allocator_acceptance_artifacts,
)
from app.migrations.versions import (
    v20260806_0246_macro_state_acceptance as acceptance_migration,
    v20260806_0247_macro_allocator_snapshot as snapshot_migration,
)


OWNER = "pilot_project_owner_personal_fund"
PAYLOAD_HASH = "a" * 64
PREFLIGHT_HASH = "b" * 64
EVIDENCE_DIGEST = "c" * 64
ACCEPTED_AT = "2026-08-05T11:00:00+00:00"
CREATED_AT = "2026-08-05T12:00:00+00:00"
EFFECTIVE_FROM = "2026-08-06"


def _public_b64(key):
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def _sign(payload, key):
    message = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {**payload, "signature": base64.b64encode(key.sign(message)).decode("ascii")}


def _write_artifacts(tmp_path, *, review_updates=None, owner_updates=None):
    reviewer_key = Ed25519PrivateKey.generate()
    owner_key = Ed25519PrivateKey.generate()
    review = {
        "schema_version": "1.0",
        "artifact": "dalio_macro_engine_allocator_independent_review",
        "owner_profile_id": OWNER,
        "reviewed_preflight_sha256": PREFLIGHT_HASH,
        "frozen_evidence_digest": EVIDENCE_DIGEST,
        "allocator_payload_hash": PAYLOAD_HASH,
        "reviewer": {
            "type": "process_separated_codex_reviewer",
            "identity": "independent-codex-reviewer",
            "key_id": "reviewer-key-1",
            "process_session_id": "review-session-1",
        },
        "reviewed_at": "2026-08-05T10:00:00+00:00",
        "finding_counts": {"p0": 0, "p1": 0, "p2": 0, "p3": 0},
        "final_disposition": "accepted_no_remaining_p0_p1_p2_findings",
        "authority": {
            "stage_3_accepted": False,
            "historical_pit_authorized": False,
            "candidate_admission_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    if review_updates:
        review.update(review_updates)
    review = _sign(review, reviewer_key)
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
    review_hash = hashlib.sha256(review_path.read_bytes()).hexdigest()

    owner = {
        "schema_version": "1.0",
        "artifact": "macro_state_allocator_owner_acceptance",
        "owner_profile_id": OWNER,
        "decision": "accepted_for_paper_allocator",
        "allocator_payload_hash": PAYLOAD_HASH,
        "independent_review_sha256": review_hash,
        "accepted_at": ACCEPTED_AT,
        "acceptance_created_at": CREATED_AT,
        "effective_from_anchor": EFFECTIVE_FROM,
        "signer": {"identity": "contact@example.com", "key_id": "owner-key-1"},
        "authority": {
            "paper_allocator_authorized": True,
            "stage_3_accepted": False,
            "historical_pit_authorized": False,
            "candidate_admission_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    if owner_updates:
        owner.update(owner_updates)
    owner = _sign(owner, owner_key)
    owner_path = tmp_path / "owner.json"
    owner_path.write_text(json.dumps(owner, sort_keys=True), encoding="utf-8")
    owner_hash = hashlib.sha256(owner_path.read_bytes()).hexdigest()
    return {
        "review_path": review_path,
        "review_hash": review_hash,
        "owner_path": owner_path,
        "owner_hash": owner_hash,
        "reviewer_key": reviewer_key,
        "owner_key": owner_key,
    }


def _validate(artifacts, **updates):
    values = {
        "owner_profile_id": OWNER,
        "allocator_payload_hash": PAYLOAD_HASH,
        "independent_review_sha256": artifacts["review_hash"],
        "owner_acceptance_sha256": artifacts["owner_hash"],
        "accepted_at": ACCEPTED_AT,
        "acceptance_created_at": CREATED_AT,
        "effective_from_anchor": EFFECTIVE_FROM,
        "review_path": str(artifacts["review_path"]),
        "owner_acceptance_path": str(artifacts["owner_path"]),
        "reviewer_public_key_b64": _public_b64(artifacts["reviewer_key"]),
        "owner_public_key_b64": _public_b64(artifacts["owner_key"]),
        "reviewer_key_id": "reviewer-key-1",
        "owner_key_id": "owner-key-1",
        "reviewer_identity": "independent-codex-reviewer",
        "owner_identity": "contact@example.com",
        "reviewed_preflight_sha256": PREFLIGHT_HASH,
        "frozen_evidence_digest": EVIDENCE_DIGEST,
    }
    values.update(updates)
    return validate_allocator_acceptance_artifacts(**values)


def test_valid_signed_artifacts_are_accepted(tmp_path):
    assert _validate(_write_artifacts(tmp_path)) is True


@pytest.mark.parametrize("value", [None, "", "a" * 63, "g" * 64, 123, True])
def test_sha256_validator_rejects_malformed_values(value):
    assert is_sha256(value) is False


@pytest.mark.parametrize(
    "raw",
    ['["not an object"]', '{"a":1,"a":2}', '{"v":NaN}', '{"v":Infinity}', '{"v":-Infinity}'],
)
def test_strict_json_rejects_ambiguous_or_non_finite_payloads(raw):
    with pytest.raises(ValueError):
        loads_strict_json(raw)


def test_missing_configuration_fails_closed(monkeypatch):
    for name in (
        "INDEPENDENT_REVIEW_PATH", "OWNER_ACCEPTANCE_PATH", "REVIEWER_PUBLIC_KEY_B64",
        "OWNER_PUBLIC_KEY_B64", "REVIEWER_KEY_ID", "OWNER_KEY_ID", "REVIEWER_IDENTITY",
        "OWNER_IDENTITY", "PREFLIGHT_SHA256", "FROZEN_EVIDENCE_DIGEST",
    ):
        monkeypatch.delenv(f"FUND_MACRO_STATE_{name}", raising=False)
    assert validate_allocator_acceptance_artifacts(
        owner_profile_id=OWNER,
        allocator_payload_hash=PAYLOAD_HASH,
        independent_review_sha256="d" * 64,
        owner_acceptance_sha256="e" * 64,
        accepted_at=ACCEPTED_AT,
        acceptance_created_at=CREATED_AT,
        effective_from_anchor=EFFECTIVE_FROM,
    ) is False


def test_file_tampering_breaks_byte_hash_binding(tmp_path):
    artifacts = _write_artifacts(tmp_path)
    artifacts["review_path"].write_text(artifacts["review_path"].read_text() + "\n")
    assert not _validate(artifacts)


def test_wrong_signer_keys_reject_fabricated_artifacts(tmp_path):
    artifacts = _write_artifacts(tmp_path)
    wrong_key = Ed25519PrivateKey.generate()
    assert not _validate(artifacts, reviewer_public_key_b64=_public_b64(wrong_key))
    assert not _validate(artifacts, owner_public_key_b64=_public_b64(wrong_key))


@pytest.mark.parametrize(
    "review_updates",
    [
        {"reviewed_preflight_sha256": "d" * 64},
        {"frozen_evidence_digest": "d" * 64},
        {"allocator_payload_hash": "d" * 64},
        {"final_disposition": "rejected"},
        {"finding_counts": {"p0": 0, "p1": 1, "p2": 0, "p3": 0}},
        {"authority": {"stage_3_accepted": True}},
    ],
)
def test_review_must_bind_exact_package_payload_and_authority(tmp_path, review_updates):
    assert not _validate(_write_artifacts(tmp_path, review_updates=review_updates))


@pytest.mark.parametrize(
    "owner_updates",
    [
        {"owner_profile_id": "another_owner"},
        {"decision": "accepted_for_live_allocator"},
        {"allocator_payload_hash": "d" * 64},
        {"independent_review_sha256": "d" * 64},
        {"accepted_at": "2026-08-04T11:00:00+00:00"},
        {"effective_from_anchor": "2026-08-04"},
        {"unexpected": "field"},
        {"authority": {"paper_allocator_authorized": True, "historical_pit_authorized": True}},
    ],
)
def test_owner_artifact_must_match_exact_signed_paper_contract(tmp_path, owner_updates):
    assert not _validate(_write_artifacts(tmp_path, owner_updates=owner_updates))


@pytest.mark.parametrize(
    ("accepted_at", "created_at", "effective"),
    [
        ("2026-08-05T09:00:00+00:00", CREATED_AT, EFFECTIVE_FROM),
        (ACCEPTED_AT, "2026-08-05T10:00:00+00:00", EFFECTIVE_FROM),
        (ACCEPTED_AT, CREATED_AT, "2026-08-04"),
        ("2026-08-05T11:00:00", CREATED_AT, EFFECTIVE_FROM),
    ],
)
def test_chronology_and_effective_date_are_fail_closed(tmp_path, accepted_at, created_at, effective):
    artifacts = _write_artifacts(tmp_path)
    assert not _validate(
        artifacts,
        accepted_at=accepted_at,
        acceptance_created_at=created_at,
        effective_from_anchor=effective,
    )


def test_future_dated_acceptance_is_not_valid_before_claimed_time(tmp_path):
    artifacts = _write_artifacts(tmp_path)
    assert not _validate(
        artifacts,
        now_utc=datetime(2026, 8, 5, 10, 0, tzinfo=timezone.utc),
    )


def test_symlink_and_oversized_artifacts_are_rejected(tmp_path):
    artifacts = _write_artifacts(tmp_path)
    symlink = tmp_path / "review-link.json"
    os.symlink(artifacts["review_path"], symlink)
    assert not _validate(artifacts, review_path=str(symlink))

    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"x" * (MAX_ARTIFACT_BYTES + 1))
    oversized_hash = hashlib.sha256(oversized.read_bytes()).hexdigest()
    assert not _validate(
        artifacts,
        review_path=str(oversized),
        independent_review_sha256=oversized_hash,
    )


def test_snapshot_migration_is_idempotent_and_does_not_hide_missing_prerequisite(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    with engine.begin() as conn:
        with pytest.raises(Exception):
            snapshot_migration.upgrade(conn)
        acceptance_migration.upgrade(conn)
        snapshot_migration.upgrade(conn)
        snapshot_migration.upgrade(conn)
