from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import replace

import pytest

from app.fund_policy import pit_trust_service_v1 as service


NOW = 1_800_000_000
KEYS = {
    "client-root": b"client root",
    "client-1": b"client one",
    "exception-root": b"exception root",
    "exception-issuer": b"exception issuer",
    "exception-status": b"exception status",
    "offline-root": b"offline root",
    "service-1": b"service one",
    "audit-1": b"audit one",
}


def _pin(key_id: str, epoch: int = 1) -> service.KeyPin:
    return service.KeyPin(key_id, epoch, hashlib.sha256(KEYS[key_id]).hexdigest())


def _signed_registry(crypto: service.DeterministicTestCrypto) -> service.ClientKeyRegistry:
    value = service.ClientKeyRegistry("clients", 1, (_pin("client-1"),), (), "client-root", "")
    return replace(
        value,
        signature=crypto.sign("client-root", "pit/client-registry/v1", service.canonical_json(value.unsigned())),
    )


def _signed_exception_registry(
    crypto: service.DeterministicTestCrypto,
) -> service.ExceptionAuthorityRegistry:
    value = service.ExceptionAuthorityRegistry(
        "exceptions", 1, (_pin("exception-issuer"),), (_pin("exception-status"),), (), "exception-root", ""
    )
    return replace(
        value,
        signature=crypto.sign(
            "exception-root", "pit/exception-registry/v1", service.canonical_json(value.unsigned())
        ),
    )


def _signed_trust_root(
    crypto: service.DeterministicTestCrypto,
    clients: service.ClientKeyRegistry,
    exceptions: service.ExceptionAuthorityRegistry,
) -> service.ServiceTrustRoot:
    value = service.ServiceTrustRoot(
        trust_root_id="root",
        epoch=1,
        client_registry_digest=crypto.digest("pit/client-registry/content/v1", service.canonical_json(clients)),
        exception_registry_digest=crypto.digest(
            "pit/exception-registry/content/v1", service.canonical_json(exceptions)
        ),
        approved_deployments=(service.Deployment("reference", 1, "a" * 64),),
        service_key=_pin("service-1"),
        audit_key=_pin("audit-1"),
        offline_root_key_id="offline-root",
        signature="",
    )
    return replace(
        value,
        signature=crypto.sign(
            "offline-root", "pit/service-trust-root/v1", service.canonical_json(value.unsigned())
        ),
    )


@pytest.fixture
def context():
    crypto = service.DeterministicTestCrypto(KEYS)
    clients = _signed_registry(crypto)
    exceptions = _signed_exception_registry(crypto)
    trust = _signed_trust_root(crypto, clients, exceptions)
    instance = service.PitTrustServiceV1(
        sqlite3.connect(":memory:"),
        crypto=crypto,
        client_registry=clients,
        exception_registry=exceptions,
        trust_root=trust,
        pinned_client_root_key_id="client-root",
        pinned_exception_root_key_id="exception-root",
        pinned_offline_root_key_id="offline-root",
        policy=service.AdmissionPolicy(("owner",), ("feature-a", "feature-b"), 10),
        now=lambda: NOW,
    )
    return instance, crypto, clients, exceptions, trust


def _handshake(
    crypto: service.DeterministicTestCrypto,
    clients: service.ClientKeyRegistry,
    exceptions: service.ExceptionAuthorityRegistry,
    trust: service.ServiceTrustRoot,
) -> service.HandshakeTranscript:
    value = service.HandshakeTranscript(
        protocol_id="pit-trust-service",
        protocol_version=1,
        deployment_id="reference",
        deployment_epoch=1,
        client_registry_digest=crypto.digest("pit/client-registry/content/v1", service.canonical_json(clients)),
        exception_registry_digest=crypto.digest(
            "pit/exception-registry/content/v1", service.canonical_json(exceptions)
        ),
        service_trust_root_digest=crypto.digest("pit/service-trust-root/content/v1", service.canonical_json(trust)),
        channel_binding_digest="b" * 64,
        client_nonce="client-handshake-nonce",
        service_nonce="service-handshake-nonce",
        client_key_id="client-1",
        service_key_id="service-1",
        issued_at=NOW - 10,
        expires_at=NOW + 10,
        client_signature="",
        service_signature="",
    )
    payload = service.canonical_json(value.unsigned())
    return replace(
        value,
        client_signature=crypto.sign("client-1", "pit/handshake/client/v1", payload),
        service_signature=crypto.sign("service-1", "pit/handshake/service/v1", payload),
    )


def _request(**changes) -> service.LogicalRequest:
    values = {
        "request_id": "request-1",
        "owner_id": "owner",
        "requested_features": ("feature-a",),
        "purpose": "results_blind_trust_prototype",
        "budget_units": 1,
        "issued_at": NOW - 10,
        "expires_at": NOW + 10,
        "historical_exception": None,
    }
    values.update(changes)
    return service.LogicalRequest(**values)


def _attempt(
    instance: service.PitTrustServiceV1,
    crypto: service.DeterministicTestCrypto,
    handshake: service.HandshakeTranscript,
    *,
    request: service.LogicalRequest | None = None,
    idempotency_key: str = "idem-1",
    nonce: str = "nonce-1",
) -> service.AttemptEnvelope:
    value = service.AttemptEnvelope(
        idempotency_key=idempotency_key,
        nonce=nonce,
        client_key_id="client-1",
        client_key_epoch=1,
        handshake_digest=instance.validate_handshake(handshake),
        logical_request=request or _request(),
        client_signature="",
    )
    return replace(
        value,
        client_signature=crypto.sign(
            "client-1", "pit/attempt-envelope/v1", service.canonical_json(value.unsigned())
        ),
    )


def _inputs(context, **attempt_changes):
    instance, crypto, clients, exceptions, trust = context
    handshake = _handshake(crypto, clients, exceptions, trust)
    return instance, handshake, _attempt(instance, crypto, handshake, **attempt_changes)


def test_exact_v12_contract_and_rejected_review_are_bound() -> None:
    assert hashlib.sha256(service.CONTRACT_PATH.read_bytes()).hexdigest() == service.CONTRACT_SHA256
    assert hashlib.sha256(service.REVIEW_PATH.read_bytes()).hexdigest() == service.REVIEW_SHA256


def test_canonical_json_is_recursive_and_safe_integer_only() -> None:
    assert service.canonical_json({"z": [1, {"a": True}]}) == b'{"z":[1,{"a":true}]}'
    for value in (service.MAX_SAFE_INTEGER + 1, -1, 1.25, float("nan"), {1: "bad"}):
        with pytest.raises(service.TrustServiceError):
            service.canonical_json(value)


def test_recursive_registry_order_uniqueness_and_signatures_fail_closed(context) -> None:
    _, crypto, clients, _, _ = context
    duplicate = replace(clients, keys=(_pin("client-1"), _pin("client-1")))
    with pytest.raises(service.TrustServiceError, match="sorted and unique"):
        duplicate.validate(crypto, "client-root")
    with pytest.raises(service.TrustServiceError, match="signature"):
        replace(clients, signature="bad").validate(crypto, "client-root")


def test_handshake_binds_version_channel_deployment_and_both_signers(context) -> None:
    instance, crypto, clients, exceptions, trust = context
    handshake = _handshake(crypto, clients, exceptions, trust)
    assert len(instance.validate_handshake(handshake)) == 64
    with pytest.raises(service.TrustServiceError):
        instance.validate_handshake(replace(handshake, protocol_version=2))
    with pytest.raises(service.TrustServiceError):
        instance.validate_handshake(replace(handshake, channel_binding_digest="c" * 64))


def test_bounded_oversize_handling_never_requires_unbounded_body() -> None:
    body, rejection = service.PitTrustServiceV1.bounded_body(
        b"x" * (service.OVERSIZE_PREFIX_BYTES + 100), authenticated_length=1_000_000
    )
    assert body is None
    assert rejection == {
        "kind": "request_too_large",
        "authenticated_length": 1_000_000,
        "observed_prefix_length": service.OVERSIZE_PREFIX_BYTES,
        "prefix_digest": hashlib.sha256(
            b"pit/oversize-prefix/v1\0" + b"x" * service.OVERSIZE_PREFIX_BYTES
        ).hexdigest(),
        "connection_action": "close_without_reading_remainder",
    }
    assert service.PitTrustServiceV1.bounded_body(b"ok", authenticated_length=2) == (b"ok", None)


def test_pre_digest_rejection_has_explicit_artifact_and_audit(context) -> None:
    instance = context[0]
    _, artifact = instance.bounded_body(b"prefix", authenticated_length=70_000)
    response = instance.record_pre_digest_rejection(artifact)
    assert response.artifact_type == "pre_digest_rejection"
    assert instance.db.execute("SELECT count(*) FROM requests").fetchone()[0] == 0
    assert instance.verify_audit_chain()
    with pytest.raises(service.TrustServiceError, match="pre-digest"):
        instance.record_pre_digest_rejection({"kind": "request_too_large"})


def test_success_commits_processing_result_and_audits_atomically(context) -> None:
    instance, handshake, attempt = _inputs(context)
    response = instance.handle(attempt, handshake, lambda _: {"reference": "synthetic-only"})
    assert response.status == "results_blind_reference_result"
    row = instance.db.execute("SELECT * FROM requests").fetchone()
    assert row["state"] == "COMMITTED"
    assert instance.db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 2
    assert instance.verify_audit_chain()


def test_single_sqlite_transaction_rolls_back_state_nonce_and_artifact_together(context) -> None:
    instance, handshake, attempt = _inputs(context)
    instance.db.execute(
        "CREATE TRIGGER reject_audit BEFORE INSERT ON audit_events BEGIN SELECT RAISE(ABORT, 'audit down'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="audit down"):
        instance.handle(attempt, handshake, lambda _: {"reference": "must-rollback"})
    assert instance.db.execute("SELECT count(*) FROM requests").fetchone()[0] == 0
    assert instance.db.execute("SELECT count(*) FROM nonces").fetchone()[0] == 0
    assert instance.db.execute("SELECT count(*) FROM artifacts").fetchone()[0] == 0


def test_committed_retry_creates_exact_observation_without_reexecution(context) -> None:
    instance, handshake, attempt = _inputs(context)
    calls = 0

    def execute(_):
        nonlocal calls
        calls += 1
        return {"reference": "synthetic-only"}

    first = instance.handle(attempt, handshake, execute)
    retry = _attempt(instance, context[1], handshake, nonce="nonce-2")
    second = instance.handle(retry, handshake, execute)
    assert calls == 1
    assert second.status == "committed_retry"
    stored_digest = instance.db.execute("SELECT result_digest FROM requests").fetchone()[0]
    assert second.artifact["result_digest"] == stored_digest
    assert first.receipt["artifact_digest"] != service.ZERO_DIGEST
    assert instance.verify_audit_chain()


def test_processing_state_returns_an_explicit_in_progress_observation(context) -> None:
    instance, handshake, attempt = _inputs(context)
    logical_digest = context[1].digest(
        "pit/logical-request/v1", service.canonical_json(attempt.logical_request)
    )
    instance.db.execute(
        "INSERT INTO requests VALUES (?, ?, 'PROCESSING', NULL, NULL, ?)",
        (attempt.idempotency_key, logical_digest, NOW - 1),
    )
    instance.db.commit()
    response = instance.handle(attempt, handshake, lambda _: pytest.fail("must not execute"))
    assert response.status == "in_progress"
    assert response.artifact == {"kind": "in_progress", "updated_at": NOW - 1}
    assert instance.verify_audit_chain()


def test_idempotency_conflict_is_observed_without_mutating_committed_state(context) -> None:
    instance, handshake, attempt = _inputs(context)
    instance.handle(attempt, handshake, lambda _: {"reference": "one"})
    conflict = _attempt(
        instance, context[1], handshake, request=_request(request_id="different"), nonce="nonce-2"
    )
    response = instance.handle(conflict, handshake, lambda _: {"reference": "two"})
    assert response.status == "idempotency_conflict"
    assert instance.db.execute("SELECT state FROM requests").fetchone()[0] == "COMMITTED"


def test_existing_state_never_bypasses_authorization_or_nonce_admission(context) -> None:
    instance, handshake, attempt = _inputs(context)
    instance.handle(attempt, handshake, lambda _: {"reference": "one"})
    unauthorized = _attempt(
        instance,
        context[1],
        handshake,
        request=_request(owner_id="unauthorized"),
        nonce="nonce-2",
    )
    rejected = instance.handle(unauthorized, handshake, lambda _: pytest.fail("must not execute"))
    assert rejected.artifact == {
        "kind": "admission_rejected",
        "reason": "authorized",
        "nonce_consumed": True,
        "main_state_unchanged": True,
    }
    replay = _attempt(instance, context[1], handshake, nonce="nonce-1")
    replay_rejected = instance.handle(replay, handshake, lambda _: pytest.fail("must not execute"))
    assert replay_rejected.artifact["reason"] == "nonce_fresh"
    assert instance.db.execute("SELECT state FROM requests").fetchone()[0] == "COMMITTED"


@pytest.mark.parametrize(
    ("logical_request", "reason"),
    [
        (_request(owner_id="unauthorized"), "authorized"),
        (_request(requested_features=("feature-z",)), "authorized"),
        (_request(budget_units=11), "within_budget"),
    ],
)
def test_admission_predicates_are_computed_before_total_dispatch(context, logical_request, reason) -> None:
    instance, handshake, attempt = _inputs(context, request=logical_request)
    response = instance.handle(attempt, handshake, lambda _: pytest.fail("must not execute"))
    assert response.status == "admission_rejected"
    assert response.artifact["reason"] == reason
    assert instance.db.execute("SELECT state FROM requests").fetchone()[0] == "FAILED_FINAL"
    assert instance.verify_audit_chain()


def test_nonce_replay_is_an_audited_final_transition(context) -> None:
    instance, handshake, first = _inputs(context, idempotency_key="first")
    instance.handle(first, handshake, lambda _: {"reference": "one"})
    replay = _attempt(instance, context[1], handshake, idempotency_key="second", nonce="nonce-1")
    response = instance.handle(replay, handshake, lambda _: pytest.fail("must not execute"))
    assert response.status == "admission_rejected"
    assert response.artifact["reason"] == "nonce_fresh"


def test_retryable_failure_has_artifact_and_new_nonce_takeover(context) -> None:
    instance, handshake, attempt = _inputs(context)
    response = instance.handle(
        attempt, handshake, lambda _: (_ for _ in ()).throw(service.RetryableExecutionError("later"))
    )
    assert response.status == "retryable_failure"
    assert instance.db.execute("SELECT state FROM requests").fetchone()[0] == "FAILED_RETRYABLE"
    retry = _attempt(instance, context[1], handshake, nonce="nonce-2")
    completed = instance.handle(retry, handshake, lambda _: {"reference": "recovered"})
    assert completed.status == "results_blind_reference_result"
    assert instance.verify_audit_chain()


def test_unexpected_executor_failure_is_contained_and_audited(context) -> None:
    instance, handshake, attempt = _inputs(context)
    response = instance.handle(attempt, handshake, lambda _: 1 / 0)
    assert response.artifact == {
        "kind": "retryable_failure",
        "reason": "contained_internal_failure:ZeroDivisionError",
    }
    assert instance.db.execute("SELECT state FROM requests").fetchone()[0] == "FAILED_RETRYABLE"


def test_final_failure_and_retry_observation_are_explicit(context) -> None:
    instance, handshake, attempt = _inputs(context)
    instance.handle(attempt, handshake, lambda _: (_ for _ in ()).throw(service.FinalExecutionError("no")))
    retry = _attempt(instance, context[1], handshake, nonce="nonce-2")
    response = instance.handle(retry, handshake, lambda _: pytest.fail("must not execute"))
    assert response.status == "final_retry"
    assert response.artifact["stored_artifact"]["kind"] == "final_failure"


def _signed_exception(
    crypto: service.DeterministicTestCrypto, *, status: str = "active"
) -> service.HistoricalExceptionBinding:
    value = service.HistoricalExceptionBinding(
        "exception-1", 1, "exception-issuer", "d" * 64, status, NOW + 10,
        "", "exception-status", "",
    )
    issuer = crypto.sign(
        "exception-issuer", "pit/historical-exception/v1", service.canonical_json(value.unsigned_issuer())
    )
    status_signature = crypto.sign(
        "exception-status", "pit/exception-status/v1", service.canonical_json(value.unsigned_status())
    )
    return replace(value, issuer_signature=issuer, status_signature=status_signature)


def test_historical_exception_binds_issuer_status_and_result(context) -> None:
    instance, handshake, _ = _inputs(context)
    exception = _signed_exception(context[1])
    attempt = _attempt(instance, context[1], handshake, request=_request(historical_exception=exception))
    response = instance.handle(attempt, handshake, lambda _: {"reference": "exception-test"})
    assert response.artifact["historical_exception_digest"] != service.ZERO_DIGEST
    assert instance.verify_audit_chain()


def test_invalid_exception_status_fails_before_executor(context) -> None:
    instance, handshake, _ = _inputs(context)
    exception = _signed_exception(context[1], status="revoked")
    attempt = _attempt(instance, context[1], handshake, request=_request(historical_exception=exception))
    response = instance.handle(attempt, handshake, lambda _: pytest.fail("must not execute"))
    assert response.artifact["reason"] == "exception_valid"


def test_audit_tampering_is_detected(context) -> None:
    instance, handshake, attempt = _inputs(context)
    instance.handle(attempt, handshake, lambda _: {"reference": "synthetic-only"})
    instance.db.execute("UPDATE audit_events SET artifact_digest = ? WHERE sequence = 1", ("f" * 64,))
    assert instance.verify_audit_chain() is False


def test_authority_is_completely_closed() -> None:
    assert service.prototype_authority()
    assert all(value is False for value in service.prototype_authority().values())


def test_prototype_contract_document_is_strict_and_bound() -> None:
    path = service.REPO_ROOT / "docs/fund/stage3-pit-trust-service-prototype-v1-2026-08-08.json"
    payload = json.loads(path.read_text(encoding="ascii"))
    assert payload["status"] == "results_blind_in_process_reference_prototype_only"
    assert payload["bindings"]["pit_v12_independent_review"]["sha256"] == service.REVIEW_SHA256
    assert payload["wire_type_registry"]["all_recursive_types_fully_defined"] is True
    assert payload["state_machine"]["predicates_computed_before_dispatch"] is True
    assert payload["transactional_substrate"]["single_sqlite_transaction"] is True
    assert all(value is False for value in payload["authority"].values())
