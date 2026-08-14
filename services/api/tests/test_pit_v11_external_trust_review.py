from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v11_external_trust_contract as contract
from app.fund_policy import pit_v11_external_trust_review as review


def _review_payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _contract_payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_and_rejects_v11() -> None:
    assert review.load_and_validate_pit_v11_external_trust_review() == {
        "valid": True,
        "verdict": "v11_rejected_as_implementable_external_trust_protocol_architecture_contract",
        "P1_findings": 6,
        "P2_findings": 1,
        "semantic_rebinding_attacks_accepted": 6,
        "service_or_deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_reviewed_package_is_hash_bound_and_unchanged() -> None:
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_rejection_with_zero_authority() -> None:
    payload = _review_payload()
    assert payload["additive_review_only"] is True
    assert payload["review_boundary"]["reviewed_v11_files_edited"] is False
    assert payload["verdict"]["v11_accepted_as_implementable_architecture_contract"] is False
    assert all(value is False for value in payload["preserved_authorities"].values())


@pytest.mark.parametrize(
    ("attack", "mutate"),
    [
        ("signature_algorithm_replaced_with_unsigned", lambda b: b["canonicalization_and_cryptography"].__setitem__("signature", "unsigned")),
        ("seven_cross_object_equalities_replaced_with_noops", lambda b: b["result_content_and_equality"].__setitem__("cross_object_equalities", ["noop"] * 7)),
        ("authorization_tuple_emptied", lambda b: b["authorization_and_policy"].__setitem__("exact_authorization_tuple", [])),
        ("historical_exception_verification_order_emptied", lambda b: b["historical_exception_lifecycle"].__setitem__("verification_order", [])),
        ("approved_deployment_record_schema_emptied", lambda b: b["exact_schemas"]["client_trust_registry"].__setitem__("approved_deployment_exact_fields", [])),
        ("result_reference_fetch_rule_replaced_with_public_unverified", lambda b: b["exact_schemas"]["result_reference"].__setitem__("fetch_rule", "public_unverified")),
    ],
)
def test_bound_v11_validator_accepts_material_weakening_after_semantic_rebind(
    monkeypatch: pytest.MonkeyPatch, attack: str, mutate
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
    assert attack in _review_payload()["attack_evidence"]["accepted_critical_weakenings"]
    assert contract.validate_pit_v11_external_trust_contract(payload)["valid"] is True


def test_retry_and_conflict_paths_have_no_exact_observational_schema() -> None:
    body = _contract_payload()["contract_body"]
    rules = body["request_idempotency_replay_state_machine"]["existing_state_rules"]
    assert "signed_audited_conflict_result" in rules["COMMITTED_different_logical_digest"]
    assert "in_progress_abstain" in rules["PROCESSING_same_logical_digest"]
    assert set(body["exact_schemas"]) == set(contract.EXACT_SCHEMA_FIELDS)
    assert "observational_response" not in body["exact_schemas"]
    assert "conflict_response" not in body["exact_schemas"]
    assert "in_progress_response" not in body["exact_schemas"]


def test_audit_event_has_references_but_no_exact_schema_or_domain() -> None:
    body = _contract_payload()["contract_body"]
    assert {"audit_previous_hash", "audit_event_hash"} <= set(
        body["exact_schemas"]["commit_receipt"]["exact_fields"]
    )
    assert "audit_event" not in body["exact_schemas"]
    assert "audit_event" not in body["canonicalization_and_cryptography"]["domain_separators"]


def test_client_trust_registry_does_not_pin_audit_or_offline_root_keys() -> None:
    fields = set(
        _contract_payload()["contract_body"]["exact_schemas"]["client_trust_registry"]["exact_fields"]
    )
    assert "approved_response_keys" in fields
    assert "approved_audit_keys" not in fields
    assert "approved_service_registry_roots" not in fields


def test_historical_exception_is_not_bound_to_delivered_artifacts() -> None:
    schemas = _contract_payload()["contract_body"]["exact_schemas"]
    delivered = set(schemas["result_object"]["exact_fields"])
    delivered |= set(schemas["precommit_envelope"]["exact_fields"])
    delivered |= set(schemas["commit_receipt"]["exact_fields"])
    assert not {"historical_exception_digest", "exception_epoch", "exception_status_registry_digest"} & delivered


def test_unsigned_integer_range_exceeds_interoperable_json_safe_integer() -> None:
    rule = _contract_payload()["contract_body"]["canonicalization_and_cryptography"]["unsigned_integer"]
    assert "18446744073709551615" in rule
    assert 18_446_744_073_709_551_615 > 9_007_199_254_740_991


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
        review.validate_pit_v11_external_trust_review(payload)


def test_unrebound_review_mutation_rejects_at_canonical_hash() -> None:
    payload = copy.deepcopy(_review_payload())
    payload["verdict"]["v11_accepted_as_implementable_architecture_contract"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v11_external_trust_review(payload)


def test_reviewed_v11_hashes_remain_exact_after_review() -> None:
    expected = {
        binding["path"]: binding["sha256"] for binding in review.EXPECTED_BINDINGS.values()
    }
    assert {
        path: hashlib.sha256((review.REPO_ROOT / path).read_bytes()).hexdigest()
        for path in expected
    } == expected
