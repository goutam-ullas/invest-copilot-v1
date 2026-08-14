from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v9_external_trust_contract as contract


def _payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _rebind(monkeypatch: pytest.MonkeyPatch, payload: dict) -> None:
    monkeypatch.setattr(contract, "CANONICAL_SHA256", contract.canonical_hash(payload))


def test_canonical_architecture_contract_validates_and_proves_no_deployment() -> None:
    assert contract.load_and_validate_pit_v9_external_trust_contract() == {
        "valid": True,
        "status": "withheld_results_blind_architecture_contract",
        "external_service_implemented": False,
        "deployment_attested": False,
        "penetration_review_passed": False,
        "production_data_authorized": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }
    assert contract.canonical_hash(_payload()) == contract.CANONICAL_SHA256


def test_v8_rejection_and_package_are_exactly_bound() -> None:
    payload = _payload()
    assert payload["bindings"]["pit_v8_rejection"]["role"] == (
        "binding_rejection_and_required_v9_threat_model"
    )
    for binding in payload["bindings"].values():
        path = contract.REPO_ROOT / binding["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


@pytest.mark.parametrize(
    ("section", "key", "unsafe"),
    [
        ("architecture_boundary", "trust_service_runs_in_separate_OS_process_or_separately_deployed_service", False),
        ("architecture_boundary", "research_process_has_no_filesystem_credentials_database_credentials_provider_credentials_signing_keys_or_decryption_keys_used_by_service", False),
        ("architecture_boundary", "synthetic_test_harness_is_not_a_trust_service_and_cannot_satisfy_deployment_gates", False),
        ("authenticated_IPC_contract", "authorization_is_deny_by_default", False),
        ("authenticated_IPC_contract", "plaintext_fallback_allowed", True),
        ("authenticated_IPC_contract", "caller_supplied_resolver_policy_parser_rows_payload_or_keys_authorized", True),
        ("manifest_and_provenance_contract", "manifest_signature_verified_against_non_caller_controlled_trust_root", False),
        ("manifest_and_provenance_contract", "rows_are_derived_only_by_the_bound_parser_from_bound_payload_bytes", False),
        ("manifest_and_provenance_contract", "caller_supplied_extracted_rows_authorized", True),
        ("governed_policy_registry_contract", "dataset_or_request_may_override_policy", True),
        ("request_lifecycle_contract", "same_idempotency_key_with_different_request_digest_is_rejected", False),
        ("request_lifecycle_contract", "nonce_replay_across_identity_manifest_origin_or_policy_is_rejected", False),
        ("key_lifecycle_contract", "shared_static_application_secret_allowed", True),
        ("audit_contract", "research_process_cannot_delete_rewrite_or_suppress_service_audit_events", False),
        ("threat_model", "fail_closed_on_unverifiable_identity_signature_digest_policy_provenance_chronology_nonce_key_or_audit_state", False),
        ("required_deployment_evidence", "code_contract_proves_external_service_deployment", True),
        ("required_deployment_evidence", "architecture_validation_is_not_deployment_attestation", False),
    ],
)
def test_attack_semantics_fail_even_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, section: str, key: str, unsafe: object
) -> None:
    payload = _payload()
    payload[section][key] = unsafe
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError):
        contract.validate_pit_v9_external_trust_contract(payload)


@pytest.mark.parametrize(
    ("field", "unsafe"),
    [
        ("status", "accepted_production_foundation"),
        ("purpose", "authorize_live_trading"),
        ("owner_profile_id", "different_owner"),
        ("research_profile_id", "production"),
        ("as_of_date", "2099-01-01"),
    ],
)
def test_identity_escalation_fails_after_rebind(
    monkeypatch: pytest.MonkeyPatch, field: str, unsafe: str
) -> None:
    payload = _payload()
    payload[field] = unsafe
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="identity"):
        contract.validate_pit_v9_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.CLOSED_AUTHORITY_KEYS))
def test_every_authority_escalation_fails_after_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = _payload()
    payload["authority"][key] = True
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="authority"):
        contract.validate_pit_v9_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.FALSE_DEPLOYMENT_KEYS))
def test_unattested_deployment_claim_fails_after_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = _payload()
    payload["required_deployment_evidence"][key] = True
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="deployment"):
        contract.validate_pit_v9_external_trust_contract(payload)


def test_same_process_boundary_and_real_service_code_are_absent() -> None:
    public = set(vars(contract))
    forbidden = {
        "construct_features", "create_service", "create_resolver", "install_resolver",
        "connect", "serve", "parse_payload", "fetch_values", "query_database",
    }
    assert not (public & forbidden)
    payload = _payload()
    assert payload["architecture_boundary"]["network_or_local_IPC_endpoint_implemented"] is False
    assert payload["architecture_boundary"]["production_service_deployed"] is False
    assert payload["results_blind_boundary"]["real_service_created"] is False


def test_manifest_binding_cannot_be_dropped_or_replaced_after_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _payload()
    payload["manifest_and_provenance_contract"]["manifest_exactly_binds"].remove(
        "parser_artifact_digest"
    )
    payload["manifest_and_provenance_contract"]["manifest_exactly_binds"].append(
        "caller_assertion"
    )
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError):
        contract.validate_pit_v9_external_trust_contract(payload)


def test_threat_model_cannot_silently_drop_hostile_research_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _payload()
    payload["threat_model"]["in_scope"].remove("hostile_or_compromised_research_process")
    payload["threat_model"]["in_scope"].append("cooperative_callers_only")
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError):
        contract.validate_pit_v9_external_trust_contract(payload)


def test_attack_matrix_cannot_be_weakened_after_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _payload()
    payload["attack_model_acceptance_tests"]["claim_of_deployment_from_code_only_fails_contract"] = False
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="attack"):
        contract.validate_pit_v9_external_trust_contract(payload)


def test_binding_hash_mutation_fails_even_after_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = copy.deepcopy(_payload())
    payload["bindings"]["pit_v8_rejection"]["sha256"] = "0" * 64
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="binding"):
        contract.validate_pit_v9_external_trust_contract(payload)
