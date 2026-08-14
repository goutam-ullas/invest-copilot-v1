from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v10_external_trust_contract as contract
from app.fund_policy import pit_v10_external_trust_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _v10_payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch: pytest.MonkeyPatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_pit_v10_external_trust_review(payload)


def test_repository_review_validates_and_rejects_v10_as_implementable() -> None:
    assert review.load_and_validate_pit_v10_external_trust_review() == {
        "valid": True,
        "verdict": "v10_rejected_as_implementable_external_trust_protocol_architecture_contract",
        "protocol_draft_status_preserved": True,
        "P1_findings": 6,
        "P2_findings": 2,
        "v11_corrections_unmet": 10,
        "service_or_deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }
    assert review.canonical_hash(_payload()) == review.CANONICAL_SHA256


def test_exact_v10_package_is_hash_bound_and_unchanged() -> None:
    assert set(review.EXPECTED_BINDINGS) == {
        "pit_v10_contract",
        "pit_v10_validator",
        "pit_v10_tests",
    }
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_and_not_implementation_or_deployment_evidence() -> None:
    payload = _payload()
    assert payload["additive_review_only"] is True
    assert payload["review_boundary"]["reviewed_v10_files_edited"] is False
    assert payload["exact_package_closure"]["review_closure_is_service_implementation_or_deployment_evidence"] is False
    assert payload["verdict"]["v10_accepted_as_implementable_architecture_contract"] is False
    assert payload["verdict"]["v10_accepted_as_service_implementation_or_deployment_evidence"] is False


def test_attack_evidence_matches_bound_v10_contract() -> None:
    payload = _payload()
    evidence = payload["attack_evidence"]
    v10 = _v10_payload()
    request_fields = set(v10["request_contract"]["exact_fields"])
    response_fields = set(v10["response_and_signature_contract"]["exact_fields"])
    assert {"request_nonce", "idempotency_key", "request_digest"} <= request_fields
    assert {
        "request_digest",
        "feature_contract_digest",
        "service_deployment_digest",
        "result_payload",
        "result_reference",
        "service_signature",
    } <= response_fields
    assert evidence["signed_at_and_atomic_commit_temporal_cycle_found"] is (
        v10["response_and_signature_contract"]["signed_at_uses_trusted_service_time_and_cannot_precede_audit_commit"]
        and "final_response_bytes_and_digest" in v10["atomic_commit_contract"]["transactional_state"]
        and v10["atomic_commit_contract"]["durable_commit_and_fsync_or_equivalent_confirmed_before_signed_response_release"]
    )
    assert evidence["result_payload_and_response_decision_equality_rule_present"] is False
    assert evidence["client_approved_deployment_registry_present"] is False


@pytest.mark.parametrize(
    ("section", "key", "unsafe"),
    [
        ("request_contract", "request_digest_must_be_recomputed_before_authorization", False),
        ("response_and_signature_contract", "signed_at_uses_trusted_service_time_and_cannot_precede_audit_commit", False),
        ("response_and_signature_contract", "idempotent_retry_returns_byte_identical_signed_response", False),
        ("policy_epoch_and_rollback_contract", "revoked_epoch_is_never_admissible_including_historical_reconstruction", False),
        ("authorization_contract", "registry_is_service_owned_signed_versioned_content_addressed_and_deny_by_default", False),
        ("resource_control_contract", "resource_limits_cannot_be_overridden_by_request", False),
        ("atomic_commit_contract", "durable_commit_and_fsync_or_equivalent_confirmed_before_signed_response_release", False),
    ],
)
def test_bound_v10_validator_accepts_critical_weakening_after_dual_hash_rebind(
    monkeypatch: pytest.MonkeyPatch, section: str, key: str, unsafe: object
) -> None:
    payload = _v10_payload()
    payload[section][key] = unsafe
    monkeypatch.setattr(contract, "CANONICAL_SHA256", contract.canonical_hash(payload))
    monkeypatch.setattr(
        contract,
        "SECTION_SHA256",
        {**contract.SECTION_SHA256, section: contract.canonical_hash(payload[section])},
    )
    assert contract.validate_pit_v10_external_trust_contract(payload)["valid"] is True


def test_canonical_mutation_fails_before_semantic_validation() -> None:
    payload = _payload()
    payload["verdict"]["v10_accepted_as_implementable_architecture_contract"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v10_external_trust_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p["bindings"]["pit_v10_contract"].update(role="accepted_contract"), "bindings differs"),
        (lambda p: p["review_boundary"].update(real_service_created=True), "review boundary differs"),
        (lambda p: p["review_boundary"].update(real_predictor_values_accessed=True), "review boundary differs"),
        (lambda p: p["exact_package_closure"].update(review_closure_is_service_implementation_or_deployment_evidence=True), "package closure differs"),
        (lambda p: p["verdict"].update(v10_accepted_as_implementable_architecture_contract=True), "rejection verdict differs"),
        (lambda p: p["verdict"].update(v10_accepted_as_service_implementation_or_deployment_evidence=True), "rejection verdict differs"),
        (lambda p: p["attack_evidence"].update(dual_hash_semantic_rebinding_attacks_accepted_by_v10_validator=0), "attack evidence differs"),
        (lambda p: p["findings"]["P1"][0].update(finding="commit_order_is_implementable"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][1].update(required_remediation="none"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][2].update(evidence="result_contract_is_unambiguous"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][3].update(severity="P2"), "P1 finding semantics differ"),
        (lambda p: p["findings"]["P1"][4].update(finding_id="P1_transport_complete"), "P1 finding registry differs"),
        (lambda p: p["findings"]["P1"][5].update(finding="semantic_validation_is_independent"), "P1 finding content differs"),
        (lambda p: p["findings"]["P2"][0].update(finding="overload_path_is_reserved"), "P2 finding content differs"),
        (lambda p: p["findings"]["P2"][1].update(required_remediation="none"), "P2 finding content differs"),
        (lambda p: p["accepted_components"].update(all_service_data_model_allocation_order_and_trade_authorities_remain_closed=False), "accepted components differs"),
        (lambda p: p["required_v11_corrections"].update(noncircular_sign_commit_and_receipt_protocol="complete"), "v11 corrections differ"),
        (lambda p: p["required_v11_corrections"].pop("reserved_bounded_overload_and_rejection_path"), "v11 corrections differ"),
        (lambda p: p["preserved_authorities"].update(external_service_deployment_authorized=True), "authorities differs"),
        (lambda p: p["preserved_authorities"].update(predictor_value_access_authorized=True), "authorities differs"),
        (lambda p: p["preserved_authorities"].update(trades_authorized=0), "authorities differs"),
        (lambda p: p["verification"].update(service_credentials_values_databases_or_provider_endpoints_used=True), "verification differs"),
    ],
)
def test_semantic_mutations_cannot_weaken_review(
    monkeypatch: pytest.MonkeyPatch, mutate, message: str
) -> None:
    _semantic_mutation(monkeypatch, mutate, message)


@pytest.mark.parametrize("key", sorted(review.EXPECTED_AUTHORITIES))
def test_every_authority_remains_closed_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = _payload()
    payload["preserved_authorities"][key] = True
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match="authorities differs"):
        review.validate_pit_v10_external_trust_review(payload)


def test_all_findings_accepted_components_and_v11_corrections_are_frozen() -> None:
    payload = _payload()
    for severity, expected_ids in review.EXPECTED_FINDING_IDS.items():
        assert [item["finding_id"] for item in payload["findings"][severity]] == expected_ids
    assert payload["accepted_components"] == review.EXPECTED_ACCEPTED_COMPONENTS
    assert set(payload["required_v11_corrections"]) == review.REQUIRED_V11_CORRECTIONS
    assert all(value == "required_unmet" for value in payload["required_v11_corrections"].values())


def test_original_v10_validator_still_reports_zero_authority() -> None:
    result = contract.load_and_validate_pit_v10_external_trust_contract()
    assert result["service_implemented"] is False
    assert result["deployment_attested"] is False
    assert result["production_data_authorized"] is False
    assert result["value_access_authorized"] is False
    assert result["model_authorized"] is False
    assert result["allocation_authorized"] is False
    assert result["trades_authorized"] is False
