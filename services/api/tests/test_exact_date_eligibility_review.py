from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import exact_date_eligibility_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_review_validates_narrow_upper_bound_only() -> None:
    assert review.load_and_validate_exact_date_eligibility_review() == {
        "valid": True, "issuer_anchor_count": 183, "issuer_return_month_upper_bound": 182,
        "joint_eligibility_accepted": False, "open_P1_findings": 1,
        "outcome_access_authorized": False, "trades_authorized": False,
    }


def test_all_reviewed_package_and_six_source_bytes_are_closed() -> None:
    payload = _payload()
    assert len(payload["bindings"]) == 10
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_findings_and_successor_requirements_are_preserved() -> None:
    payload = _payload()
    assert payload["severity_counts"] == {"P0": 0, "P1": 2, "P2": 3, "P3": 0}
    assert payload["verdict"]["issuer_183_anchor_result_accepted_as_reproducible"] is True
    assert payload["verdict"]["authoritative_joint_eligibility_accepted"] is False
    assert payload["required_successor_controls"]["DEXUSEU_export_attestation"]["plain_caller_supplied_file_hash_is_sufficient"] is False
    assert all(value is False for value in payload["preserved_authority"].values())


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="joint_eligibility_accepted"), "identity"),
        (lambda p: p.update(owner_profile_id="other"), "identity"),
        (lambda p: p["bindings"].pop("source_gold"), "binding registry"),
        (lambda p: p["bindings"]["preflight_scanner"].update(role="unbound"), "binding identity"),
        (lambda p: p["review_boundary"].update(database_rows_accessed=True), "boundary"),
        (lambda p: p["severity_counts"].update(P1=0), "severity"),
        (lambda p: p["findings"][0].update(id="REMOVED"), "findings"),
        (lambda p: p["verified_execution"].update(issuer_anchor_count=184), "execution"),
        (lambda p: p["verdict"].update(authoritative_joint_eligibility_accepted=True), "verdict"),
        (lambda p: p["required_successor_controls"]["DEXUSEU_export_attestation"].update(plain_caller_supplied_file_hash_is_sufficient=True), "DEXUSEU"),
        (lambda p: p["required_successor_controls"]["parser_fixes"].update(value_columns_deserialized=True), "parser"),
        (lambda p: p["required_successor_controls"]["successor_hash_closure"].update(independent_successor_review_required=False), "closure"),
        (lambda p: p["preserved_authority"].update(outcome_value_access_authorized=True), "authority"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_semantic_mutations_fail_after_canonical_rebind(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_exact_date_eligibility_review(payload)


def test_unrebound_mutation_fails_canonical_boundary() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_exact_date_eligibility_review(payload)


def test_artifact_is_ascii_and_exact_requested_path() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage3-stage4-exact-date-eligibility-independent-review-2026-08-08.json"
