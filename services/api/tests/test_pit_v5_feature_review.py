from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import pit_v5_feature_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_pit_v5_feature_review(payload)


def test_repository_review_validates_and_rejects_v5_foundation_acceptance():
    assert review.load_and_validate_pit_v5_feature_review() == {
        "valid": True,
        "verdict": "v5_rejected_as_foundation_contract",
        "P0_findings": 2,
        "P1_findings": 5,
        "P2_findings": 3,
        "remediation_gates_unmet": 10,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_every_reviewed_artifact_is_bound_by_exact_bytes():
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_and_v5_remains_byte_identical():
    payload = _payload()
    assert payload["additive_review_only"] is True
    for name in ("pit_v5_contract", "pit_v5_constructor_validator", "pit_v5_tests"):
        binding = payload["bindings"][name]
        assert hashlib.sha256((review.REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_canonical_mutation_fails_before_semantic_validation():
    payload = _payload()
    payload["verdict"]["v5_accepted_as_foundation_contract"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v5_feature_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p["bindings"]["pit_v5_contract"].update(role="accepted_contract"), "bindings differs"),
        (lambda p: p["review_boundary"].update(predictor_values_accessed=True), "review boundary differs"),
        (lambda p: p["review_boundary"].update(database_rows_accessed=0), "review boundary differs"),
        (lambda p: p["verdict"].update(v5_accepted_as_foundation_contract=True), "rejection verdict differs"),
        (lambda p: p["findings"]["P0"][0].update(severity="P1"), "P0 finding semantics differ"),
        (lambda p: p["findings"]["P0"][0].update(finding="numeric issue resolved"), "P0 finding content differs"),
        (lambda p: p["findings"]["P0"][1].update(required_remediation="none"), "P0 finding content differs"),
        (lambda p: p["findings"]["P1"][0].update(evidence="current review"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][1].update(finding_id="P1_duplicate_conflict_resolved"), "P1 finding registry differs"),
        (lambda p: p["findings"]["P1"][2].update(evidence="all outputs finite"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][3].update(required_remediation="accept INDPRO"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][4].update(finding="labels prohibited"), "P1 finding content differs"),
        (lambda p: p["findings"]["P2"][0].update(evidence="future rows ignored"), "P2 finding content differs"),
        (lambda p: p["findings"]["P2"][1].update(required_remediation="none"), "P2 finding content differs"),
        (lambda p: p["findings"]["P2"][2].update(finding="timestamps exact"), "P2 finding content differs"),
        (lambda p: p["required_remediation_gates"].update(sealed_manifest_lineage_adapter="complete"), "remediation gates differ"),
        (lambda p: p["required_remediation_gates"].pop("series_period_revision_completeness_gate"), "remediation gates differ"),
        (lambda p: p["preserved_authorities"].update(predictor_value_access_authorized=True), "authorities differs"),
        (lambda p: p["preserved_authorities"].update(trades_authorized=0), "authorities differs"),
        (lambda p: p["verification"].update(synthetic_attacks_used_only_in_memory_data=False), "verification differs"),
    ],
)
def test_semantic_mutations_cannot_weaken_the_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_all_authorities_remain_strictly_closed():
    payload = _payload()
    assert payload["preserved_authorities"] == review.EXPECTED_AUTHORITIES
    assert all(value is False for value in review.EXPECTED_AUTHORITIES.values())


def test_all_findings_and_remediation_gates_are_present():
    payload = _payload()
    assert [item["finding_id"] for item in payload["findings"]["P0"]] == review.EXPECTED_FINDING_IDS["P0"]
    assert [item["finding_id"] for item in payload["findings"]["P1"]] == review.EXPECTED_FINDING_IDS["P1"]
    assert [item["finding_id"] for item in payload["findings"]["P2"]] == review.EXPECTED_FINDING_IDS["P2"]
    assert set(payload["required_remediation_gates"]) == review.REQUIRED_GATES
    assert all(value == "required_unmet" for value in payload["required_remediation_gates"].values())
