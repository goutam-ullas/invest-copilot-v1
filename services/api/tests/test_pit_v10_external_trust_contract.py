from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v10_external_trust_contract as contract


def _payload() -> dict:
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _rebind(monkeypatch: pytest.MonkeyPatch, payload: dict) -> None:
    monkeypatch.setattr(contract, "CANONICAL_SHA256", contract.canonical_hash(payload))


def test_canonical_contract_validates_without_claiming_deployment() -> None:
    assert contract.load_and_validate_pit_v10_external_trust_contract() == {
        "valid": True,
        "status": "withheld_results_blind_architecture_only_protocol_contract",
        "v9_review_bound": True,
        "service_implemented": False,
        "deployment_attested": False,
        "production_data_authorized": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }
    assert contract.canonical_hash(_payload()) == contract.CANONICAL_SHA256


def test_v9_rejection_review_is_exactly_bound() -> None:
    binding = _payload()["bindings"]["pit_v9_independent_review"]
    path = contract.REPO_ROOT / binding["path"]
    assert path.is_file()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]
    assert binding["role"] == "binding_rejection_and_complete_required_v10_remediation"


def test_request_has_distinct_idempotency_and_digest_fields() -> None:
    fields = _payload()["request_contract"]["exact_fields"]
    assert fields.count("request_id") == 1
    assert fields.count("request_nonce") == 1
    assert fields.count("idempotency_key") == 1
    assert fields.count("request_digest") == 1
    assert len(fields) == len(set(fields))


def test_signature_envelope_is_non_self_referential_and_fully_bound() -> None:
    response = _payload()["response_and_signature_contract"]
    assert response["signature_algorithm"] == "Ed25519_RFC8032_pure_mode"
    assert response["signature_domain_separator"] == "PIT_V10_SIGNED_RESPONSE_V1_NUL"
    assert response["signature_input"].endswith(
        "canonical_response_map_with_service_signature_field_omitted"
    )
    fields = set(response["exact_fields"])
    assert {
        "request_digest",
        "feature_contract_digest",
        "service_deployment_digest",
        "signed_at",
        "result_payload",
        "result_reference",
        "result_digest",
        "service_signature",
    } <= fields


def test_policy_epochs_distinguish_prospective_and_historical_use() -> None:
    policy = _payload()["policy_epoch_and_rollback_contract"]
    assert policy["prospective_paper_research_requires_current_nonrevoked_epoch_at_request_time"]
    assert policy["historical_reconstruction_may_use_superseded_epoch_only_when_forecast_origin_is_inside_a_frozen_origin_interval_and_a_separately_signed_exception_approval_is_bound"]
    assert policy["revoked_epoch_is_never_admissible_including_historical_reconstruction"]


def test_atomic_commit_precedes_response_release() -> None:
    atomic = _payload()["atomic_commit_contract"]
    assert atomic["all_transactional_state_commits_atomically_or_none_commits"]
    assert atomic["durable_commit_and_fsync_or_equivalent_confirmed_before_signed_response_release"]
    assert atomic["crash_before_commit_releases_no_response_and_retry_may_execute"]
    assert atomic["crash_after_commit_before_delivery_returns_committed_response_on_retry"]


def test_authorization_tuple_is_complete() -> None:
    decision = _payload()["authorization_contract"]["exact_decision_tuple"]
    joined = " ".join(decision)
    for concept in (
        "workload", "owner", "research_profile", "manifest", "feature_contract",
        "policy", "forecast_origin", "purpose",
    ):
        assert concept in joined


def test_resource_controls_cover_rate_concurrency_deadline_and_compute() -> None:
    fields = _payload()["resource_control_contract"]["service_owned_budget_exactly_binds"]
    assert {
        "maximum_requests_per_minute",
        "maximum_concurrent_requests",
        "maximum_CPU_milliseconds",
        "maximum_wall_clock_milliseconds",
        "response_deadline_milliseconds",
    } <= set(fields)


@pytest.mark.parametrize("section", sorted(contract.SECTION_SHA256))
def test_each_section_is_semantically_locked_after_canonical_rebind(
    monkeypatch: pytest.MonkeyPatch, section: str
) -> None:
    payload = _payload()
    value = payload[section]
    if isinstance(value, dict):
        first = next(iter(value))
        if isinstance(value[first], bool):
            value[first] = not value[first]
        elif isinstance(value[first], list):
            value[first] = ["weakened"]
        elif isinstance(value[first], dict):
            value[first] = {"forged": True}
        else:
            value[first] = "weakened"
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="semantics"):
        contract.validate_pit_v10_external_trust_contract(payload)


@pytest.mark.parametrize(
    ("section", "key", "unsafe"),
    [
        ("architecture_boundary", "code_validation_is_deployment_proof", True),
        ("request_contract", "request_digest_must_be_recomputed_before_authorization", False),
        ("response_and_signature_contract", "signature_input", "complete_response_including_signature"),
        ("policy_epoch_and_rollback_contract", "revoked_epoch_is_never_admissible_including_historical_reconstruction", False),
        ("authorization_contract", "registry_is_service_owned_signed_versioned_content_addressed_and_deny_by_default", False),
        ("resource_control_contract", "resource_limits_cannot_be_overridden_by_request", False),
        ("atomic_commit_contract", "durable_commit_and_fsync_or_equivalent_confirmed_before_signed_response_release", False),
    ],
)
def test_critical_protocol_weakening_fails_after_rebind(
    monkeypatch: pytest.MonkeyPatch, section: str, key: str, unsafe: object
) -> None:
    payload = _payload()
    payload[section][key] = unsafe
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError):
        contract.validate_pit_v10_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.CLOSED_AUTHORITY_KEYS))
def test_every_authority_escalation_fails_after_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = _payload()
    payload["authority"][key] = True
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="authority|semantics"):
        contract.validate_pit_v10_external_trust_contract(payload)


@pytest.mark.parametrize("key", sorted(contract.FALSE_DEPLOYMENT_KEYS))
def test_every_unattested_deployment_claim_fails_after_rebind(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    payload = _payload()
    payload["deployment_and_review_gates"][key] = True
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError, match="deployment|semantics"):
        contract.validate_pit_v10_external_trust_contract(payload)


def test_binding_mutation_fails_after_rebind(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = copy.deepcopy(_payload())
    payload["bindings"]["pit_v9_independent_review"]["sha256"] = "0" * 64
    _rebind(monkeypatch, payload)
    with pytest.raises(ValueError):
        contract.validate_pit_v10_external_trust_contract(payload)


@pytest.mark.parametrize(
    ("field", "unsafe"),
    [
        ("status", "accepted_production_foundation"),
        ("purpose", "authorize_trading"),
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
        contract.validate_pit_v10_external_trust_contract(payload)


def test_module_contains_no_service_or_data_execution_surface() -> None:
    public = set(vars(contract))
    forbidden = {
        "create_service", "serve", "connect", "send_request", "sign_response",
        "parse_payload", "fetch_values", "query_database", "construct_features",
    }
    assert not (public & forbidden)
    payload = _payload()
    assert payload["architecture_boundary"]["service_client_server_credentials_keys_storage_and_endpoint_implemented"] is False
    assert payload["results_blind_boundary"]["predictor_values_accessed"] is False
    assert payload["results_blind_boundary"]["outcome_values_accessed"] is False
