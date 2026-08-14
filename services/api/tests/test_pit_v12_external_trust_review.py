from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v12_external_trust_contract as contract
from app.fund_policy import pit_v12_external_trust_review as review


def _review_payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _contract_payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_rejects_v12() -> None:
    assert review.load_and_validate_pit_v12_external_trust_review() == {
        "valid": True,
        "verdict": "v12_rejected_as_implementable_external_trust_protocol_architecture_contract",
        "v11_findings_closed": 2,
        "v11_findings_not_or_partially_closed": 5,
        "P1_findings": 6,
        "P2_findings": 1,
        "integrity_rebinding_attacks_rejected": 7,
        "service_or_deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_v12_package_is_hash_bound_and_unchanged() -> None:
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_rejection_with_zero_authority() -> None:
    payload = _review_payload()
    assert payload["additive_review_only"] is True
    assert payload["review_boundary"]["reviewed_v12_files_edited"] is False
    assert payload["verdict"]["v12_accepted_as_implementable_architecture_contract"] is False
    assert all(value is False for value in payload["preserved_authorities"].values())


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b["canonicalization_and_cryptography"].__setitem__("signature", "unsigned"),
        lambda b: b["idempotency_and_observational_state_machine"].__setitem__("transition_table", []),
        lambda b: b["transactional_substrate_and_audit"].__setitem__("sole_authoritative_substrate", "multiple_stores"),
        lambda b: b["exact_schemas"]["client_trust_registry"]["exact_fields"].remove("approved_audit_keys"),
        lambda b: b["exact_schemas"]["result_object"]["exact_fields"].remove("historical_exception_binding"),
        lambda b: b["canonicalization_and_cryptography"].__setitem__("json_safe_integer", "JSON_integer_0_through_18446744073709551615"),
        lambda b: b["pre_digest_invalid_request_path"].__setitem__("never_returns_result_object_observational_response_or_fabricated_logical_digest", False),
    ],
)
def test_frozen_body_rejects_integrity_rebinding(
    monkeypatch: pytest.MonkeyPatch, mutate
) -> None:
    payload = copy.deepcopy(_contract_payload())
    mutate(payload["contract_body"])
    digest = contract.semantic_hash(payload["contract_body"])
    payload["semantic_hash"]["value"] = digest
    monkeypatch.setattr(contract, "SEMANTIC_SHA256", digest)
    monkeypatch.setattr(
        contract,
        "EXPECTED_SEMANTIC_HASH",
        {**contract.EXPECTED_SEMANTIC_HASH, "value": digest},
    )
    with pytest.raises(ValueError, match="frozen executable contract body"):
        contract.validate_pit_v12_external_trust_contract(payload)


def test_recursive_wire_types_are_named_but_not_defined() -> None:
    body = _contract_payload()["contract_body"]
    undefined = {
        "approved_deployment_array",
        "key_pin_array",
        "key_record_array",
        "revocation_array",
        "identifier_to_safe_integer_map",
        "sorted_unique_feature_array_max_4096",
    }
    referenced_types = {
        field_type
        for schema in body["exact_schemas"].values()
        for field_type in schema["field_types"].values()
    }
    assert undefined <= referenced_types
    assert "type_registry" not in body
    assert "authorization_scope_digest_rule" not in body["exact_schemas"]["result_reference"]


def test_admission_dispatch_precedes_its_required_predicates() -> None:
    machine = _contract_payload()["contract_body"]["idempotency_and_observational_state_machine"]
    steps = machine["ordered_admission_steps"]
    assert steps.index("apply_exact_transition_table") < steps.index(
        "for_ABSENT_execution_only_check_nonce_replay_authorization_and_budget"
    )
    absent_conditions = {
        row["condition"] for row in machine["transition_table"] if row["prior_state"] == "ABSENT"
    }
    assert absent_conditions == {"fresh_nonce_and_authorized", "nonce_replayed"}
    assert not any("unauthorized" in condition or "over_budget" in condition for condition in absent_conditions)


def test_no_artifact_transitions_cannot_populate_mandatory_audit_artifact() -> None:
    body = _contract_payload()["contract_body"]
    machine = body["idempotency_and_observational_state_machine"]
    no_artifact = [row for row in machine["transition_table"] if row["artifact"] == "none"]
    no_artifact += [row for row in machine["final_transitions"] if row["artifact"] == "none"]
    assert len(no_artifact) == 4
    audit = body["exact_schemas"]["audit_event"]
    assert audit["field_types"]["artifact_digest"] == "digest"
    assert "none" not in audit["artifact_type_enum"]


def test_committed_retry_has_no_exact_observation_or_receipt_binding() -> None:
    body = _contract_payload()["contract_body"]
    machine = body["idempotency_and_observational_state_machine"]
    kinds = body["exact_schemas"]["observational_response"]["observation_kind_enum"]
    assert "committed_retry" not in kinds
    assert "observation_digest" in body["exact_schemas"]["observation_receipt"]["exact_fields"]
    assert "commit_a_separate_no-main-state-change_observation_audit_event" in machine[
        "committed_retry_audit_rule"
    ]


def test_client_signature_and_handshake_have_no_exact_key_trust_schemas() -> None:
    schemas = _contract_payload()["contract_body"]["exact_schemas"]
    attempt = schemas["attempt_envelope"]
    assert "client_signature" in attempt["exact_fields"]
    assert "client_key_id" in attempt["exact_fields"]
    assert "client_key_epoch" not in attempt["exact_fields"]
    assert "client_key_registry" not in schemas
    assert "handshake_transcript" not in schemas


def test_exception_binding_exists_but_exception_authority_trust_does_not() -> None:
    body = _contract_payload()["contract_body"]
    schemas = body["exact_schemas"]
    assert "historical_exception_binding" in schemas["result_object"]["exact_fields"]
    trust_fields = set(schemas["client_trust_registry"]["exact_fields"])
    assert "approved_exception_authority_roots" not in trust_fields
    assert "approved_exception_status_registry_keys" not in trust_fields
    assert "exception_authority_registry" not in schemas


def test_safe_integer_v11_finding_is_closed() -> None:
    crypto = _contract_payload()["contract_body"]["canonicalization_and_cryptography"]
    assert crypto["json_safe_integer"] == "JSON_integer_only_in_range_0_through_9007199254740991"
    assert "canonical_unsigned_decimal_string" in crypto["larger_counter_rule"]


def test_oversize_rejection_does_not_define_bounded_digest_input() -> None:
    body = _contract_payload()["contract_body"]
    path = body["pre_digest_invalid_request_path"]
    rejection = body["exact_schemas"]["pre_digest_rejection"]
    assert "request_too_large" in rejection["pre_digest_error_enum"]
    assert "hash_exact_received_request_bytes_without_parsing_values" in path["ordered_steps"]
    assert body["canonicalization_and_cryptography"]["maximum_wire_request_bytes"] == 65536
    serialized = json.dumps(path)
    assert "Content-Length" not in serialized
    assert "bounded_prefix" not in serialized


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
        review.validate_pit_v12_external_trust_review(payload)


def test_unrebound_review_acceptance_mutation_rejects() -> None:
    payload = copy.deepcopy(_review_payload())
    payload["verdict"]["v12_accepted_as_implementable_architecture_contract"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v12_external_trust_review(payload)


def test_reviewed_v12_hashes_remain_exact_after_review() -> None:
    expected = {
        binding["path"]: binding["sha256"] for binding in review.EXPECTED_BINDINGS.values()
    }
    assert {
        path: hashlib.sha256((review.REPO_ROOT / path).read_bytes()).hexdigest()
        for path in expected
    } == expected
