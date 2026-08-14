from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from app.fund_policy import pit_trust_service_v1 as service
from app.fund_policy import pit_trust_service_v1_review as review


def _load_baseline_tests():
    path = Path(__file__).with_name("test_pit_trust_service_v1.py")
    spec = importlib.util.spec_from_file_location("_pit_trust_service_v1_baseline", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BASE = _load_baseline_tests()


def _context():
    return BASE.context.__wrapped__()


def _review_payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_rejects_reference_acceptance() -> None:
    assert review.load_and_validate_pit_trust_service_v1_review() == {
        "valid": True,
        "verdict": "prototype_v1_rejected_as_reference_prototype",
        "P0_findings": 0,
        "P1_findings": 8,
        "P2_findings": 2,
        "reference_prototype_accepted": False,
        "deployed_foundation_accepted": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_prototype_package_is_hash_bound_and_unchanged() -> None:
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_rejection_with_zero_authority() -> None:
    payload = _review_payload()
    assert payload["additive_review_only"] is True
    assert payload["review_boundary"]["prototype_files_edited"] is False
    assert payload["verdict"]["prototype_v1_accepted_as_reference_prototype"] is False
    assert all(value is False for value in payload["preserved_authorities"].values())


def _file_instance(path: Path):
    crypto = service.DeterministicTestCrypto(BASE.KEYS)
    clients = BASE._signed_registry(crypto)
    exceptions = BASE._signed_exception_registry(crypto)
    trust = BASE._signed_trust_root(crypto, clients, exceptions)
    instance = service.PitTrustServiceV1(
        sqlite3.connect(path),
        crypto=crypto,
        client_registry=clients,
        exception_registry=exceptions,
        trust_root=trust,
        pinned_client_root_key_id="client-root",
        pinned_exception_root_key_id="exception-root",
        pinned_offline_root_key_id="offline-root",
        policy=service.AdmissionPolicy(("owner",), ("feature-a", "feature-b"), 10),
        now=lambda: BASE.NOW,
    )
    return instance, crypto, clients, exceptions, trust


def test_processing_is_not_visible_or_durable_during_executor(tmp_path: Path) -> None:
    instance, crypto, clients, exceptions, trust = _file_instance(tmp_path / "processing.sqlite")
    handshake = BASE._handshake(crypto, clients, exceptions, trust)
    attempt = BASE._attempt(instance, crypto, handshake)
    observed = []

    def execute(_):
        other = sqlite3.connect(tmp_path / "processing.sqlite")
        observed.append(other.execute("SELECT count(*) FROM requests").fetchone()[0])
        other.close()
        return {"reference": "synthetic"}

    instance.handle(attempt, handshake, execute)
    assert observed == [0]


def test_audit_truncation_sequence_and_receipt_gaps_are_reproduced() -> None:
    instance, crypto, clients, exceptions, trust = _context()
    handshake = BASE._handshake(crypto, clients, exceptions, trust)
    attempt = BASE._attempt(instance, crypto, handshake)
    instance.handle(attempt, handshake, lambda _: {"reference": "synthetic"})
    assert "sequence" not in {
        "event_type", "idempotency_key", "logical_digest", "artifact_type",
        "artifact_digest", "previous_digest", "created_at",
    }
    assert not instance.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%receipt%'"
    ).fetchall()
    instance.db.execute("DELETE FROM audit_events")
    instance.db.commit()
    assert instance.verify_audit_chain() is True


def test_mismatched_public_key_digest_pin_is_accepted() -> None:
    crypto = service.DeterministicTestCrypto(BASE.KEYS)
    clients = BASE._signed_registry(crypto)
    bad_pin = replace(clients.keys[0], public_key_digest="f" * 64)
    unsigned = replace(clients, keys=(bad_pin,), signature="")
    clients = replace(
        unsigned,
        signature=crypto.sign(
            "client-root", "pit/client-registry/v1", service.canonical_json(unsigned.unsigned())
        ),
    )
    exceptions = BASE._signed_exception_registry(crypto)
    trust = BASE._signed_trust_root(crypto, clients, exceptions)
    instance = service.PitTrustServiceV1(
        sqlite3.connect(":memory:"), crypto=crypto, client_registry=clients,
        exception_registry=exceptions, trust_root=trust,
        pinned_client_root_key_id="client-root", pinned_exception_root_key_id="exception-root",
        pinned_offline_root_key_id="offline-root",
        policy=service.AdmissionPolicy(("owner",), ("feature-a",), 10), now=lambda: BASE.NOW,
    )
    assert instance.client_registry.keys[0].public_key_digest == "f" * 64


def test_revoked_client_and_arbitrary_resigned_channel_are_accepted() -> None:
    crypto = service.DeterministicTestCrypto(BASE.KEYS)
    clients = BASE._signed_registry(crypto)
    revoked = service.Revocation("client-1", BASE.NOW - 1, "revoked")
    unsigned = replace(clients, revocations=(revoked,), signature="")
    clients = replace(
        unsigned,
        signature=crypto.sign(
            "client-root", "pit/client-registry/v1", service.canonical_json(unsigned.unsigned())
        ),
    )
    exceptions = BASE._signed_exception_registry(crypto)
    trust = BASE._signed_trust_root(crypto, clients, exceptions)
    instance = service.PitTrustServiceV1(
        sqlite3.connect(":memory:"), crypto=crypto, client_registry=clients,
        exception_registry=exceptions, trust_root=trust,
        pinned_client_root_key_id="client-root", pinned_exception_root_key_id="exception-root",
        pinned_offline_root_key_id="offline-root",
        policy=service.AdmissionPolicy(("owner",), ("feature-a",), 10), now=lambda: BASE.NOW,
    )
    handshake = BASE._handshake(crypto, clients, exceptions, trust)
    changed = replace(
        handshake, channel_binding_digest="c" * 64, client_signature="", service_signature=""
    )
    unsigned_bytes = service.canonical_json(changed.unsigned())
    changed = replace(
        changed,
        client_signature=crypto.sign("client-1", "pit/handshake/client/v1", unsigned_bytes),
        service_signature=crypto.sign("service-1", "pit/handshake/service/v1", unsigned_bytes),
    )
    assert len(instance.validate_handshake(changed)) == 64
    assert "measurement_digest" not in service.HandshakeTranscript.__dataclass_fields__


def test_exception_status_digest_is_not_compared_to_current_registry() -> None:
    instance, crypto, clients, exceptions, trust = _context()
    handshake = BASE._handshake(crypto, clients, exceptions, trust)
    exception = BASE._signed_exception(crypto)
    assert exception.status_registry_digest == "d" * 64
    request = BASE._request(historical_exception=exception)
    attempt = BASE._attempt(instance, crypto, handshake, request=request)
    response = instance.handle(attempt, handshake, lambda _: {"reference": "synthetic"})
    assert response.artifact["historical_exception_digest"] != service.ZERO_DIGEST
    assert not instance.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%exception_status%'"
    ).fetchall()


def test_forged_pre_digest_metadata_is_accepted() -> None:
    instance = _context()[0]
    artifact = {
        "kind": "request_too_large",
        "authenticated_length": 1,
        "observed_prefix_length": 999999,
        "prefix_digest": "a" * 64,
        "connection_action": "close_without_reading_remainder",
    }
    assert instance.record_pre_digest_rejection(artifact).artifact == artifact


def test_result_and_recursive_canonicalization_have_no_byte_limit() -> None:
    instance, crypto, clients, exceptions, trust = _context()
    handshake = BASE._handshake(crypto, clients, exceptions, trust)
    attempt = BASE._attempt(instance, crypto, handshake)
    oversized = "x" * (service.MAX_REQUEST_BYTES + 1)
    response = instance.handle(attempt, handshake, lambda _: {"reference": oversized})
    assert len(service.canonical_json(response.artifact)) > service.MAX_REQUEST_BYTES
    assert service.canonical_json("\N{SNOWMAN}") == b'"\\u2603"'


def test_idempotency_and_nonce_database_scopes_are_incomplete() -> None:
    instance = _context()[0]
    request_sql = instance.db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='requests'"
    ).fetchone()[0]
    nonce_sql = instance.db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='nonces'"
    ).fetchone()[0]
    assert "idempotency_key TEXT PRIMARY KEY" in request_sql
    assert "owner" not in request_sql and "workload" not in request_sql
    assert "PRIMARY KEY(client_key_id, nonce)" in nonce_sql


def test_prototype_does_not_self_bind_its_contract_code_or_tests() -> None:
    assert not hasattr(service, "PROTOTYPE_CONTRACT_PATH")
    assert not hasattr(service, "PROTOTYPE_CONTRACT_SHA256")
    assert not hasattr(service, "IMPLEMENTATION_SHA256")
    assert not hasattr(service, "TESTS_SHA256")
    assert not hasattr(service, "validate_prototype_contract")


def test_executor_controlled_failure_text_is_returned() -> None:
    instance, crypto, clients, exceptions, trust = _context()
    handshake = BASE._handshake(crypto, clients, exceptions, trust)
    attempt = BASE._attempt(instance, crypto, handshake)
    response = instance.handle(
        attempt,
        handshake,
        lambda _: (_ for _ in ()).throw(service.FinalExecutionError("sensitive-detail")),
    )
    assert response.artifact["reason"] == "sensitive-detail"


def test_malformed_crypto_output_is_returned_and_persisted() -> None:
    instance, base_crypto, clients, exceptions, trust = _context()

    class MalformedOutputCrypto:
        def digest(self, domain: str, payload: bytes) -> str:
            return base_crypto.digest(domain, payload)

        def sign(self, key_id: str, domain: str, payload: bytes) -> str:
            return "malformed"

        def verify(self, key_id: str, domain: str, payload: bytes, signature: str) -> bool:
            return base_crypto.verify(key_id, domain, payload, signature)

    handshake = BASE._handshake(base_crypto, clients, exceptions, trust)
    attempt = BASE._attempt(instance, base_crypto, handshake)
    instance.crypto = MalformedOutputCrypto()
    response = instance.handle(attempt, handshake, lambda _: {"reference": "synthetic"})
    assert response.receipt["signature"] == "malformed"
    assert instance.db.execute("SELECT signature FROM audit_events LIMIT 1").fetchone()[0] == "malformed"


@pytest.mark.parametrize("severity", ["P1", "P2"])
def test_finding_content_is_individually_hash_bound(severity: str) -> None:
    for finding in _review_payload()["findings"][severity]:
        assert review.canonical_hash(finding) == review.EXPECTED_FINDING_HASHES[finding["finding_id"]]


@pytest.mark.parametrize("key", sorted(review.AUTHORITY_KEYS))
def test_every_authority_escalation_is_rejected(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = copy.deepcopy(_review_payload())
    payload["preserved_authorities"][key] = True
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match="authority"):
        review.validate_pit_trust_service_v1_review(payload)


def test_unrebound_reference_acceptance_mutation_rejects() -> None:
    payload = copy.deepcopy(_review_payload())
    payload["verdict"]["prototype_v1_accepted_as_reference_prototype"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_trust_service_v1_review(payload)


def test_reviewed_prototype_hashes_remain_exact_after_review() -> None:
    expected = {
        binding["path"]: binding["sha256"] for binding in review.EXPECTED_BINDINGS.values()
    }
    assert {
        path: hashlib.sha256((review.REPO_ROOT / path).read_bytes()).hexdigest()
        for path in expected
    } == expected
