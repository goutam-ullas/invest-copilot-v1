from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v12_external_trust_contract as contract


def _payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _body(payload: dict | None = None) -> dict:
    return (payload or _payload())["contract_body"]


def _rebind_integrity_hash(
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


def test_repository_contract_validates_with_zero_operational_authority() -> None:
    assert contract.load_and_validate_pit_v12_external_trust_contract() == {
        "valid": True,
        "status": "withheld_results_blind_architecture_only_v12_contract",
        "v11_review_bound": True,
        "complete_structural_semantic_validation": True,
        "service_implemented": False,
        "deployment_attested": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_v11_review_is_bound() -> None:
    binding = _payload()["bindings"]["pit_v11_independent_review"]
    path = contract.REPO_ROOT / binding["path"]
    assert path.is_file()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]
    assert binding["role"] == "binding_rejection_and_exact_seven_finding_v12_remediation"


def test_complete_contract_body_is_frozen_independently_of_integrity_hash() -> None:
    payload = _payload()
    assert contract.semantic_hash(_body(payload)) == contract.SEMANTIC_SHA256
    assert _body(payload) == contract.EXPECTED_CONTRACT_BODY
    assert _body(payload) is not contract.EXPECTED_CONTRACT_BODY


@pytest.mark.parametrize("section", sorted(contract.EXPECTED_CONTRACT_BODY))
def test_every_contract_section_rejects_after_integrity_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, section: str
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)[section]["adversarial_extra_field"] = "weakened"
    _rebind_integrity_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="frozen executable contract body"):
        contract.validate_pit_v12_external_trust_contract(payload)


@pytest.mark.parametrize(
    ("finding", "mutate"),
    [
        (
            "independent_semantics",
            lambda b: b["canonicalization_and_cryptography"].__setitem__(
                "signature", "unsigned"
            ),
        ),
        (
            "retry_transition",
            lambda b: b["idempotency_and_observational_state_machine"].__setitem__(
                "transition_table", []
            ),
        ),
        (
            "transactional_substrate",
            lambda b: b["transactional_substrate_and_audit"].__setitem__(
                "sole_authoritative_substrate", "multiple_eventually_consistent_stores"
            ),
        ),
        (
            "audit_and_root_pins",
            lambda b: b["exact_schemas"]["client_trust_registry"].__setitem__(
                "exact_fields",
                [
                    field
                    for field in b["exact_schemas"]["client_trust_registry"]["exact_fields"]
                    if field != "approved_audit_keys"
                ],
            ),
        ),
        (
            "exception_result_binding",
            lambda b: b["exact_schemas"]["result_object"].__setitem__(
                "exact_fields",
                [
                    field
                    for field in b["exact_schemas"]["result_object"]["exact_fields"]
                    if field != "historical_exception_binding"
                ],
            ),
        ),
        (
            "unsafe_integer_rule",
            lambda b: b["canonicalization_and_cryptography"].__setitem__(
                "json_safe_integer", "JSON_integer_0_through_18446744073709551615"
            ),
        ),
        (
            "pre_digest_path",
            lambda b: b["pre_digest_invalid_request_path"].__setitem__(
                "never_returns_result_object_observational_response_or_fabricated_logical_digest",
                False,
            ),
        ),
    ],
)
def test_all_seven_review_findings_reject_after_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, finding: str, mutate
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(_body(payload))
    _rebind_integrity_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="frozen executable contract body"):
        contract.validate_pit_v12_external_trust_contract(payload)


def test_retry_conflict_and_in_progress_have_exact_schemas_and_transitions() -> None:
    body = _body()
    schemas = body["exact_schemas"]
    machine = body["idempotency_and_observational_state_machine"]
    assert {"observational_response", "observation_receipt"} <= set(schemas)
    assert schemas["observational_response"]["observation_kind_enum"] == [
        "conflict", "in_progress", "nonce_replay"
    ]
    assert len(machine["transition_table"]) == 11
    assert len(machine["final_transitions"]) == 3
    assert {
        (row["prior_state"], row["condition"], row["artifact"])
        for row in machine["transition_table"]
    } >= {
        ("PROCESSING", "same_logical_digest_and_live_lease", "observational_response_in_progress"),
        ("PROCESSING", "different_logical_digest", "observational_response_conflict"),
        ("COMMITTED", "different_logical_digest", "observational_response_conflict"),
        ("COMMITTED", "same_logical_digest", "exact_stored_precommit_and_commit_receipt"),
    }
    assert "does_not_change_main_state" in machine["observation_transaction"]


def test_one_transactional_substrate_contains_every_authoritative_record() -> None:
    substrate = _body()["transactional_substrate_and_audit"]
    assert substrate["sole_authoritative_substrate"] == (
        "single_PostgreSQL_16_or_later_database_cluster_and_database"
    )
    assert substrate["transaction_isolation"] == "SERIALIZABLE"
    assert substrate["partial_cross_store_commit_possible"] is False
    assert {
        "pit_idempotency", "pit_result_objects", "pit_commit_receipts",
        "pit_observations", "pit_pre_digest_rejections", "pit_audit_events",
    } <= set(substrate["authoritative_tables"])
    assert "non_authoritative_derivative_only" in substrate[
        "external_object_store_queue_cache_or_audit_sink"
    ]


def test_audit_event_schema_digest_genesis_and_chain_are_exact() -> None:
    body = _body()
    audit = body["exact_schemas"]["audit_event"]
    substrate = body["transactional_substrate_and_audit"]
    assert set(audit["field_types"]) == set(audit["exact_fields"])
    assert audit["digest_rule"] == (
        "PIT_V12_AUDIT_EVENT_V1_NUL_domain_digest_of_exact_audit_event"
    )
    assert audit["genesis_previous_digest"] == "64_lowercase_hex_zero_characters"
    assert "FOR_UPDATE" in substrate["sequence_concurrency"]
    assert "immediately_prior_committed_event_digest" in substrate["chain_rule"]


def test_client_pins_receipt_audit_keys_and_service_registry_offline_root() -> None:
    body = _body()
    registry = body["exact_schemas"]["client_trust_registry"]
    fields = set(registry["exact_fields"])
    assert {
        "approved_audit_keys", "minimum_audit_key_epoch",
        "approved_service_registry_offline_roots",
        "minimum_service_registry_root_epoch", "revoked_registry_root_ids",
    } <= fields
    assert "current_nonrevoked_client_trust_registry_pin" in body["exact_schemas"][
        "service_key_registry"
    ]["verification_rule"]
    assert "receipts_use_approved_audit_key" in body["client_and_key_trust"][
        "artifact_verification"
    ]


def test_historical_exception_identity_is_bound_through_receipt_and_revocation() -> None:
    body = _body()
    schemas = body["exact_schemas"]
    assert "historical_exception_binding" in schemas["result_object"]["exact_fields"]
    assert "historical_exception_binding_digest" in schemas["precommit_envelope"][
        "exact_fields"
    ]
    assert "historical_exception_binding_digest" in schemas["commit_receipt"][
        "exact_fields"
    ]
    binding = schemas["historical_exception_binding"]
    assert {
        "exception_digest", "issuer_identity", "exception_epoch",
        "exception_status_registry_digest", "exception_status_registry_epoch",
    } == set(binding["exact_fields"])
    lifecycle = body["result_exception_and_revocation_binding"]
    assert len(lifecycle["cross_artifact_equalities"]) == 5
    assert "rejects_result" in lifecycle["later_revocation"]


def test_json_numbers_are_limited_to_interoperable_safe_integer_range() -> None:
    crypto = _body()["canonicalization_and_cryptography"]
    assert crypto["json_safe_integer"] == (
        "JSON_integer_only_in_range_0_through_9007199254740991"
    )
    assert str(contract.MAX_SAFE_INTEGER) in crypto["json_safe_integer"]
    assert "canonical_unsigned_decimal_string" in crypto["larger_counter_rule"]


def test_unsafe_integer_rejects_even_after_integrity_hash_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["canonicalization_and_cryptography"]["maximum_wire_request_bytes"] = (
        contract.MAX_SAFE_INTEGER + 1
    )
    _rebind_integrity_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="unsafe integer"):
        contract.validate_pit_v12_external_trust_contract(payload)


def test_pre_digest_invalid_request_has_exact_separate_signed_path() -> None:
    body = _body()
    schemas = body["exact_schemas"]
    path = body["pre_digest_invalid_request_path"]
    rejection = schemas["pre_digest_rejection"]
    assert "pre_digest_rejection_receipt" in schemas
    assert path["no_idempotency_or_nonce_state_created"] is True
    assert path[
        "never_returns_result_object_observational_response_or_fabricated_logical_digest"
    ] is True
    assert {
        "logical_request_digest", "idempotency_key", "manifest_digest",
        "feature_contract_digest", "policy_digest", "result_reference",
    } == set(rejection["forbidden_fields"])
    assert "invalid_json" in rejection["pre_digest_error_enum"]
    assert "unsafe_integer" in rejection["pre_digest_error_enum"]
    assert path["ordered_steps"][-1] == "release_exact_rejection_and_receipt"


@pytest.mark.parametrize("key", sorted(contract.CLOSED_AUTHORITY_KEYS))
def test_every_authority_escalation_rejects_after_integrity_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["authority"][key] = True
    _rebind_integrity_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="frozen executable contract body"):
        contract.validate_pit_v12_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.FALSE_GATE_KEYS))
def test_every_unmet_gate_claim_rejects_after_integrity_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = copy.deepcopy(_payload())
    _body(payload)["deployment_and_review_gates"][key] = True
    _rebind_integrity_hash(monkeypatch, payload)
    with pytest.raises(ValueError, match="frozen executable contract body"):
        contract.validate_pit_v12_external_trust_contract(payload)


def test_v11_and_review_are_declared_immutable_and_v12_is_not_accepted() -> None:
    body = _body()
    assert body["architecture_boundary"][
        "successor_is_additive_and_does_not_modify_v11_or_its_review"
    ] is True
    assert body["deployment_and_review_gates"]["independent_v12_review_passed"] is False
    assert body["authority"]["architecture_contract_accepted"] is False


def test_module_has_no_service_database_or_value_execution_surface() -> None:
    forbidden = {
        "create_service", "serve", "listen", "connect", "execute_sql", "sign",
        "fetch_values", "query_database", "construct_features", "allocate", "trade",
    }
    assert not (set(vars(contract)) & forbidden)
    assert all(value is False for value in _body()["results_blind_boundary"].values())
