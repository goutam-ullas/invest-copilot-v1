from __future__ import annotations

import copy
import hashlib
import json
from datetime import date

import pytest

from app.fund_policy import pit_v8_feature_foundation as foundation
from app.fund_policy import pit_v8_feature_review as review


KEY = b"v8-independent-review-key-material-000000000000000000"
ORIGIN = "2020-01-31"


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _row(series: str, observed: str, available: str, value: object, sequence: int = 1) -> dict:
    return {
        "series_id": series,
        "observation_date": observed,
        "available_on": available,
        "retrieved_on": "2020-01-31",
        "release_id": f"release-{sequence}",
        "release_sequence": sequence,
        "value": value,
    }


def _revisions(end: str = "2020-12-31") -> dict:
    return {
        series: {
            "coverage_start": "1900-01-01",
            "coverage_end": end,
            "releases_complete": False,
            "sequence_verified": False,
            "publication_calendar_verified": False,
            "independently_reviewed": False,
            "evidence_hash": "e" * 64,
        }
        for series in foundation.SUPPORTED_SERIES
    }


def _harness(store_id: str = "review-store-001") -> foundation.SyntheticProcessHarness:
    return foundation.create_test_process_foundation(
        key=KEY,
        store_id=store_id,
        activated_on="2019-01-01",
        retires_on="2030-01-01",
        today=lambda: date(2020, 2, 1),
    )


def _install(
    harness: foundation.SyntheticProcessHarness,
    rows: list[dict],
    *,
    nonce: str,
    revisions: dict | None = None,
) -> str:
    payload = foundation.encode_synthetic_payload(rows)
    return harness.install_synthetic_payloads(
        payloads={"payload-1": (payload, "2020-01-31")},
        source_registry_hash="1" * 64,
        manifest_hash="2" * 64,
        archive_hash="3" * 64,
        manifest_as_of_date="2020-01-31",
        sealed_on="2020-01-31",
        issued_on="2020-02-01",
        expires_on="2021-02-01",
        revision_evidence=_revisions() if revisions is None else revisions,
        nonce=nonce,
    )


def _semantic_mutation(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_pit_v8_feature_review(payload)


def test_repository_review_validates_and_rejects_v8_foundation():
    assert review.load_and_validate_pit_v8_feature_review() == {
        "valid": True,
        "verdict": "v8_rejected_as_accepted_process_trust_feature_foundation",
        "synthetic_only_status_preserved": True,
        "P1_findings": 5,
        "P2_findings": 1,
        "successor_gates_unmet": 6,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_exact_v8_package_and_every_declared_upstream_binding_match_bytes():
    assert len(review.EXPECTED_BINDINGS) == 7
    v8_contract = json.loads((review.REPO_ROOT / review.EXPECTED_BINDINGS["pit_v8_contract"]["path"]).read_text())
    assert set(v8_contract["bindings"]) == {"pit_v7_contract", "pit_v7_foundation", "pit_v7_tests", "pit_v7_review"}
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_and_v8_package_remains_unchanged():
    payload = _payload()
    assert payload["additive_review_only"] is True
    assert payload["review_boundary"]["reviewed_v8_files_edited"] is False
    for name in ("pit_v8_contract", "pit_v8_foundation", "pit_v8_tests"):
        binding = payload["bindings"][name]
        assert hashlib.sha256((review.REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_module_guard_can_mint_nominal_production_boundary():
    resolver, installer = foundation._build_process_boundary(
        factory_guard=foundation._PROCESS_FACTORY_GUARD,
        environment="production",
        initial_key_id="review-prod-key",
        initial_key=KEY,
        activated_on="2019-01-01",
        retires_on="2030-01-01",
        today=lambda: date(2020, 2, 1),
        store_id="review-prod-store",
    )
    assert isinstance(resolver, foundation._FinalResolver)
    assert callable(installer)
    with pytest.raises(RuntimeError, match="no authorized production"):
        foundation.construct_process_trusted_forecast_features(immutable_dataset_handle="anything", origin=ORIGIN)


def test_reachable_resolver_slots_can_bypass_replay():
    harness = _harness()
    handle = _install(
        harness,
        [_row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "4")],
        nonce="review-nonce-001",
    )
    resolver = harness._SyntheticProcessHarness__resolver
    record = resolver._FinalResolver__resolve(handle, date(2020, 1, 31))
    resolver._FinalResolver__resolve = lambda *_: record
    resolver._FinalResolver__consume = lambda *_: None
    assert harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)["features_calculated"] == 1
    assert harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)["features_calculated"] == 1


def test_policy_content_can_change_without_identity_or_validator_failure(monkeypatch):
    changed = {key: (dict(value) if hasattr(value, "items") else value) for key, value in foundation._SERIES_POLICY_REGISTRY.items()}
    changed["series"] = {key: dict(value) for key, value in foundation._SERIES_POLICY_REGISTRY["series"].items()}
    changed["series"]["BAMLH0A0HYM2"]["maximum_staleness_days"] = 1_000_000
    monkeypatch.setattr(foundation, "_SERIES_POLICY_REGISTRY", foundation._freeze(changed))
    assert foundation.validate_pit_v8_contract(json.loads(foundation.DEFAULT_PATH.read_text()))["valid"] is True
    harness = _harness("review-store-002")
    handle = _install(
        harness,
        [_row("BAMLH0A0HYM2", "2010-01-01", "2010-01-01", "4")],
        nonce="review-nonce-002",
    )
    result = harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 400.0


def test_failed_verification_burns_handle_before_valid_use():
    harness = _harness("review-store-003")
    handle = _install(
        harness,
        [_row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "4")],
        nonce="review-nonce-003",
        revisions=_revisions("2020-01-31"),
    )
    with pytest.raises(ValueError, match="excludes origin"):
        harness.construct(immutable_dataset_handle=handle, origin="2020-02-29")
    with pytest.raises(ValueError, match="nonce replay"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_same_release_sequence_can_change_value_at_a_later_availability_date():
    harness = _harness("review-store-004")
    handle = _install(
        harness,
        [
            _row("BAMLH0A0HYM2", "2020-01-29", "2020-01-29", "1", 1),
            _row("BAMLH0A0HYM2", "2020-01-29", "2020-01-30", "9", 1),
        ],
        nonce="review-nonce-004",
    )
    result = harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 900.0


def test_canonical_payload_correspondence_is_retained_but_external_identity_is_synthetic():
    harness = _harness("review-store-005")
    handle = _install(
        harness,
        [_row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "7")],
        nonce="review-nonce-005",
    )
    result = harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 700.0
    assert result["features_admitted"] == 0
    assert result["model_use_authorized"] is False


def test_canonical_mutation_fails_before_semantic_validation():
    payload = _payload()
    payload["verdict"]["v8_accepted_as_process_trust_feature_foundation"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v8_feature_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p["bindings"]["pit_v8_foundation"].update(role="accepted_foundation"), "bindings differs"),
        (lambda p: p["review_boundary"].update(real_predictor_values_accessed=True), "review boundary differs"),
        (lambda p: p["exact_bundle_closure"].update(review_closure_changes_v8_acceptance=True), "bundle closure differs"),
        (lambda p: p["verdict"].update(v8_accepted_as_process_trust_feature_foundation=True), "rejection verdict differs"),
        (lambda p: p["synthetic_attack_evidence"].update(module_exposed_factory_guard_minted_nominal_production_resolver=False), "attack evidence differs"),
        (lambda p: p["findings"]["P1"][0].update(finding="trust_boundary_is_secure"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][1].update(required_remediation="none"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][2].update(evidence="handle_is_reusable"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][3].update(severity="P2"), "P1 finding semantics differ"),
        (lambda p: p["findings"]["P1"][4].update(finding_id="P1_bundle_accepted"), "P1 finding registry differs"),
        (lambda p: p["findings"]["P2"][0].update(finding="external_provenance_proven"), "P2 finding content differs"),
        (lambda p: p["required_successor_gates"].update(authenticated_immutable_governed_policy_content="complete"), "successor gates differ"),
        (lambda p: p["required_successor_gates"].pop("unambiguous_evidence_backed_release_chronology"), "successor gates differ"),
        (lambda p: p["preserved_authorities"].update(predictor_value_access_authorized=True), "authorities differs"),
        (lambda p: p["preserved_authorities"].update(trades_authorized=0), "authorities differs"),
        (lambda p: p["verification"].update(real_values_or_external_endpoints_used=True), "verification differs"),
    ],
)
def test_semantic_mutations_cannot_weaken_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_all_authorities_and_successor_gates_remain_closed():
    payload = _payload()
    assert payload["preserved_authorities"] == review.EXPECTED_AUTHORITIES
    assert all(value is False for value in review.EXPECTED_AUTHORITIES.values())
    assert set(payload["required_successor_gates"]) == review.REQUIRED_GATES
    assert all(value == "required_unmet" for value in payload["required_successor_gates"].values())


def test_all_findings_are_present_in_ranked_order():
    payload = _payload()
    for severity, expected in review.EXPECTED_FINDING_IDS.items():
        assert [item["finding_id"] for item in payload["findings"][severity]] == expected
