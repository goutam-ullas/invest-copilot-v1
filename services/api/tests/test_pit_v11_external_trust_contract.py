from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v11_external_trust_contract as contract


def _payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _body(payload: dict) -> dict:
    return payload["contract_body"]


def _rebind_only_semantic_hash(
    monkeypatch: pytest.MonkeyPatch, payload: dict
) -> None:
    digest = contract.semantic_hash(_body(payload))
    payload["semantic_hash"]["value"] = digest
    monkeypatch.setattr(contract, "SEMANTIC_SHA256", digest)
    monkeypatch.setattr(
        contract,
        "EXPECTED_SEMANTIC_HASH",
        {**contract.EXPECTED_SEMANTIC_HASH, "value": digest},
    )


def test_repository_contract_validates_without_creating_authority() -> None:
    assert contract.load_and_validate_pit_v11_external_trust_contract() == {
        "valid": True,
        "status": "withheld_results_blind_architecture_only_v11_contract",
        "v10_review_bound": True,
        "one_semantic_hash": True,
        "service_implemented": False,
        "deployment_attested": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_v10_review_is_bound() -> None:
    binding = _payload()["bindings"]["pit_v10_independent_review"]
    path = contract.REPO_ROOT / binding["path"]
    assert path.is_file()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]
    assert binding["role"] == "binding_rejection_and_exact_required_v11_remediation"


def test_one_semantic_hash_covers_complete_contract_body() -> None:
    payload = _payload()
    assert payload["semantic_hash"] == contract.EXPECTED_SEMANTIC_HASH
    assert contract.semantic_hash(_body(payload)) == contract.SEMANTIC_SHA256
    crypto = _body(payload)["canonicalization_and_cryptography"]
    assert crypto["only_one_semantic_hash_path"] is True
    assert crypto["section_or_alternate_semantic_hashes_for_acceptance_forbidden"] is True


def test_precommit_sign_then_atomic_commit_receipt_is_noncircular() -> None:
    body = _body(_payload())
    precommit = body["exact_schemas"]["precommit_envelope"]
    receipt = body["exact_schemas"]["commit_receipt"]
    flow = body["sign_commit_and_delivery"]
    assert "before_atomic_commit" in precommit["signed_at_rule"]
    assert "during_atomic_commit_preparation" in receipt["committed_at_rule"]
    assert flow["precommit_signed_at_precedes_atomic_commit"] is True
    assert flow["receipt_committed_at_is_assigned_inside_atomic_commit_preparation"] is True
    assert flow["ordered_steps"][-1] == "release_exact_precommit_and_receipt_bytes"


def test_logical_request_and_attempt_digests_are_distinct() -> None:
    schemas = _body(_payload())["exact_schemas"]
    logical_fields = schemas["logical_request"]["exact_fields"]
    attempt_fields = schemas["attempt_envelope"]["exact_fields"]
    assert "idempotency_key" in logical_fields
    assert "logical_request_digest" not in logical_fields
    assert {"logical_request_digest", "attempt_digest", "attempt_nonce"} <= set(attempt_fields)
    assert schemas["attempt_envelope"]["logical_request_digest_input"] == "logical_request"


def test_idempotency_lookup_precedes_nonce_replay_and_retry_uses_fresh_nonce() -> None:
    state = _body(_payload())["request_idempotency_replay_state_machine"]
    steps = state["ordered_steps"]
    assert steps.index("lookup_idempotency_state_before_nonce_replay_decision") < steps.index(
        "for_ABSENT_only_check_attempt_nonce_replay_and_authorization"
    )
    assert "every_attempt_uses_a_fresh_nonce_including_retries" in state["nonce_rules"]
    assert "COMMITTED_same_logical_digest" in state["existing_state_rules"]
    assert "any_different_logical_digest" in state["existing_state_rules"]


def test_result_has_one_content_addressed_source_of_truth() -> None:
    body = _body(_payload())
    result = body["result_content_and_equality"]
    schemas = body["exact_schemas"]
    assert result["single_delivery_mode"] == "content_addressed_result_object_only"
    assert result["result_object_is_canonical_source_of_truth"] is True
    assert schemas["result_object"]["decision_and_reason_codes_exist_only_in_result_object"] is True
    precommit_fields = schemas["precommit_envelope"]["exact_fields"]
    assert "result_reference" in precommit_fields
    assert not {"result_payload", "decision", "reason_codes"} & set(precommit_fields)
    assert len(result["cross_object_equalities"]) == 7


def test_client_registry_enforces_deployment_and_minimum_epochs() -> None:
    body = _body(_payload())
    registry = body["exact_schemas"]["client_trust_registry"]
    assert registry["registry_owner"] == "client_trust_administrator_not_the_service"
    assert {
        "approved_deployments", "minimum_deployment_epoch", "approved_response_keys",
        "minimum_service_key_epoch", "minimum_transport_key_epoch",
        "revoked_deployments", "revoked_key_ids",
    } <= set(registry["exact_fields"])
    checks = set(body["authenticated_transport_and_handshake"]["client_checks_before_request"])
    assert {"deployment_digest_approved", "deployment_epoch_at_or_above_minimum", "deployment_not_revoked"} <= checks


def test_key_registry_and_authenticated_handshake_are_complete() -> None:
    body = _body(_payload())
    handshake = body["authenticated_transport_and_handshake"]
    keys = body["exact_schemas"]["service_key_registry"]
    assert handshake["transport"] == "TLS_1.3_mutual_authentication_only"
    assert handshake["allowed_cipher_suites"] == ["TLS_AES_256_GCM_SHA384"]
    assert "channel_binding" in handshake
    assert keys["offline_root_pinning_required"] is True
    assert {"response_keys", "audit_keys", "transport_keys", "revocations"} <= set(keys["exact_fields"])


def test_resource_failure_has_reserved_audited_path() -> None:
    resource = _body(_payload())["resource_exhaustion_and_failure"]
    assert "separate_preallocated_capacity" in resource["reserved_rejection_lane"]
    assert "do_not_accept_application_request" in resource["admission_rule"]
    assert "complete_normal_sign_commit_receipt_path" in resource["normal_exhaustion_rule"]
    assert "disable_application_admission" in resource["reserved_lane_exhaustion_rule"]
    assert "emergency_journal" in resource["audit_failure_rule"]
    assert resource["unbounded_fallback_plaintext_unsigned_response_or_untrusted_cache"] == "forbidden"


def test_historical_exception_has_full_lifecycle() -> None:
    body = _body(_payload())
    exception = body["exact_schemas"]["historical_exception"]
    status = body["exact_schemas"]["exception_status_registry"]
    lifecycle = body["historical_exception_lifecycle"]
    assert {"exception_epoch", "supersedes_exception_id", "issuer_key_epoch", "exception_signature"} <= set(exception["exact_fields"])
    assert {"active_exception_digests", "revoked_exception_digests", "superseded_exception_digests"} <= set(status["exact_fields"])
    for rule in ("activation_rule", "revocation_rule", "supersession_rule", "expiry_rule", "rollback_rule", "audit_rule"):
        assert rule in lifecycle


@pytest.mark.parametrize(
    ("section", "key", "unsafe", "message"),
    [
        ("architecture_boundary", "production_service_or_data_path_created", True, "architecture boundary"),
        ("canonicalization_and_cryptography", "only_one_semantic_hash_path", False, "single semantic hash"),
        ("canonicalization_and_cryptography", "section_or_alternate_semantic_hashes_for_acceptance_forbidden", False, "alternate semantic hash"),
        ("authenticated_transport_and_handshake", "transport", "plaintext", "transport"),
        ("result_content_and_equality", "single_delivery_mode", "inline_or_reference", "result delivery"),
        ("sign_commit_and_delivery", "precommit_signed_at_precedes_atomic_commit", False, "precommit timing"),
        ("sign_commit_and_delivery", "receipt_committed_at_is_assigned_inside_atomic_commit_preparation", False, "commit receipt timing"),
        ("authorization_and_policy", "revoked_policy_epoch", "historically_admissible", "revoked policy"),
        ("resource_exhaustion_and_failure", "unbounded_fallback_plaintext_unsigned_response_or_untrusted_cache", "allowed", "resource fallback"),
        ("historical_exception_lifecycle", "rollback_rule", "allow_older_registry", "historical exception"),
    ],
)
def test_critical_semantics_reject_even_after_semantic_hash_rebind(
    monkeypatch: pytest.MonkeyPatch,
    section: str,
    key: str,
    unsafe: object,
    message: str,
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)[section][key] = unsafe
    _rebind_only_semantic_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match=message):
        contract.validate_pit_v11_external_trust_contract(payload)


@pytest.mark.parametrize(
    ("schema", "key", "unsafe", "message"),
    [
        ("precommit_envelope", "signed_at_rule", "signed_after_commit", "signed_at"),
        ("commit_receipt", "committed_at_rule", "client_supplied", "commit timing"),
        ("result_object", "decision_and_reason_codes_exist_only_in_result_object", False, "duplicate"),
        ("client_trust_registry", "registry_owner", "service", "client trust ownership"),
        ("service_key_registry", "offline_root_pinning_required", False, "offline key root"),
        ("historical_exception", "exception_epoch_rule", "mutable", "exception epoch"),
        ("exception_status_registry", "registry_epoch_rule", "rollback_allowed", "rollback protection"),
    ],
)
def test_schema_semantics_reject_after_hash_rebind(
    monkeypatch: pytest.MonkeyPatch,
    schema: str,
    key: str,
    unsafe: object,
    message: str,
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["exact_schemas"][schema][key] = unsafe
    _rebind_only_semantic_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match=message):
        contract.validate_pit_v11_external_trust_contract(payload)


@pytest.mark.parametrize("schema", sorted(contract.EXACT_SCHEMA_FIELDS))
def test_every_exact_schema_rejects_field_weakening_after_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, schema: str
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["exact_schemas"][schema]["exact_fields"] = ["weakened"]
    _rebind_only_semantic_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="exact fields"):
        contract.validate_pit_v11_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.CLOSED_AUTHORITY_KEYS))
def test_every_authority_escalation_rejects_after_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["authority"][key] = True
    _rebind_only_semantic_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="authority"):
        contract.validate_pit_v11_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.FALSE_GATE_KEYS))
def test_every_unmet_gate_claim_rejects_after_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["deployment_and_review_gates"][key] = True
    _rebind_only_semantic_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="deployment gate"):
        contract.validate_pit_v11_external_trust_contract(payload)


def test_binding_mutation_rejects() -> None:
    payload = copy.deepcopy(_payload())
    payload["bindings"]["pit_v10_independent_review"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="binding"):
        contract.validate_pit_v11_external_trust_contract(payload)


def test_v10_is_not_modified_or_claimed_as_accepted() -> None:
    body = _body(_payload())
    assert body["architecture_boundary"]["successor_is_additive_and_does_not_modify_v10"] is True
    assert body["deployment_and_review_gates"]["independent_v11_review_passed"] is False
    assert body["authority"]["architecture_contract_accepted"] is False


def test_module_has_no_service_or_data_execution_surface() -> None:
    forbidden = {
        "create_service", "serve", "listen", "connect", "handshake", "sign",
        "fetch_values", "query_database", "construct_features", "allocate", "trade",
    }
    assert not (set(vars(contract)) & forbidden)
    blind = _body(_payload())["results_blind_boundary"]
    assert all(value is False for value in blind.values())
