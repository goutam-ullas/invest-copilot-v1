from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v9_external_trust_contract as contract
from app.fund_policy import pit_v9_external_trust_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _v9_payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch: pytest.MonkeyPatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_pit_v9_external_trust_review(payload)


def test_repository_review_validates_and_rejects_v9_architecture_acceptance() -> None:
    assert review.load_and_validate_pit_v9_external_trust_review() == {
        "valid": True,
        "verdict": "v9_rejected_as_accepted_external_trust_service_architecture_contract",
        "requirements_draft_status_preserved": True,
        "P1_findings": 7,
        "P2_findings": 1,
        "successor_gates_unmet": 10,
        "deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_v9_package_is_hash_bound_and_unchanged() -> None:
    assert set(review.EXPECTED_BINDINGS) == {
        "pit_v9_contract",
        "pit_v9_validator",
        "pit_v9_tests",
    }
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_and_not_deployment_evidence() -> None:
    payload = _payload()
    assert payload["additive_review_only"] is True
    assert payload["review_boundary"]["reviewed_v9_files_edited"] is False
    assert payload["exact_package_closure"]["review_closure_is_deployment_evidence"] is False
    assert payload["verdict"]["v9_accepted_as_deployment_evidence"] is False


def test_attack_evidence_matches_the_frozen_v9_wire_contract() -> None:
    payload = _payload()
    evidence = payload["attack_evidence"]
    v9 = _v9_payload()
    request_fields = set(v9["authenticated_IPC_contract"]["request_exact_fields"])
    response_fields = set(v9["authenticated_IPC_contract"]["response_exact_fields"])
    assert evidence["request_exact_fields_include_idempotency_key"] == (
        "idempotency_key" in request_fields
    )
    assert evidence["request_exact_fields_include_request_digest"] == (
        "request_digest" in request_fields
    )
    assert evidence["request_exact_fields_include_request_freshness_fields"] == (
        {"request_created_at", "request_expires_at"} <= request_fields
    )
    assert evidence["response_exact_fields_include_request_digest"] == (
        "request_digest" in response_fields
    )
    assert evidence["response_exact_fields_include_feature_contract_digest"] == (
        "feature_contract_digest" in response_fields
    )
    assert evidence["response_exact_fields_include_service_deployment_digest"] == (
        "service_deployment_digest" in response_fields
    )
    assert evidence["response_exact_fields_include_authenticated_result_payload_or_reference"] == bool(
        {"result_payload", "result_reference"} & response_fields
    )
    assert evidence["service_signature_is_itself_inside_the_claimed_complete_signed_response"] is (
        "service_signature" in response_fields
        and v9["authenticated_IPC_contract"]["service_signature_covers_complete_response"] is True
    )


def test_canonical_mutation_fails_before_semantic_validation() -> None:
    payload = _payload()
    payload["verdict"]["v9_accepted_as_external_trust_service_architecture_contract"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v9_external_trust_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p["bindings"]["pit_v9_contract"].update(role="accepted_contract"), "bindings differs"),
        (lambda p: p["review_boundary"].update(real_service_created=True), "review boundary differs"),
        (lambda p: p["review_boundary"].update(real_predictor_values_accessed=True), "review boundary differs"),
        (lambda p: p["exact_package_closure"].update(review_closure_is_deployment_evidence=True), "package closure differs"),
        (lambda p: p["verdict"].update(v9_accepted_as_external_trust_service_architecture_contract=True), "rejection verdict differs"),
        (lambda p: p["verdict"].update(v9_accepted_as_deployment_evidence=True), "rejection verdict differs"),
        (lambda p: p["attack_evidence"].update(request_exact_fields_include_idempotency_key=True), "attack evidence differs"),
        (lambda p: p["attack_evidence"].update(response_exact_fields_include_authenticated_result_payload_or_reference=True), "attack evidence differs"),
        (lambda p: p["findings"]["P1"][0].update(finding="request_schema_is_complete"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][1].update(required_remediation="none"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][2].update(evidence="response_is_fully_bound"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][3].update(severity="P2"), "P1 finding semantics differ"),
        (lambda p: p["findings"]["P1"][4].update(finding_id="P1_rollback_complete"), "P1 finding registry differs"),
        (lambda p: p["findings"]["P1"][5].update(finding="audit_is_atomic"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][6].update(finding="authorization_is_executable"), "P1 finding content differs"),
        (lambda p: p["findings"]["P2"][0].update(finding="resource_controls_complete"), "P2 finding content differs"),
        (lambda p: p["required_successor_gates"].update(implementable_request_and_idempotency_schema="complete"), "successor gates differ"),
        (lambda p: p["required_successor_gates"].pop("bounded_resource_and_overload_policy"), "successor gates differ"),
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
        review.validate_pit_v9_external_trust_review(payload)


def test_all_findings_and_successor_gates_are_present_in_ranked_order() -> None:
    payload = _payload()
    for severity, expected_ids in review.EXPECTED_FINDING_IDS.items():
        assert [item["finding_id"] for item in payload["findings"][severity]] == expected_ids
    assert set(payload["required_successor_gates"]) == review.REQUIRED_GATES
    assert all(
        value == "required_unmet"
        for value in payload["required_successor_gates"].values()
    )


def test_original_v9_validator_still_reports_all_operational_authorities_closed() -> None:
    result = contract.load_and_validate_pit_v9_external_trust_contract()
    assert result["external_service_implemented"] is False
    assert result["deployment_attested"] is False
    assert result["production_data_authorized"] is False
    assert result["value_access_authorized"] is False
    assert result["model_authorized"] is False
    assert result["allocation_authorized"] is False
    assert result["trades_authorized"] is False
