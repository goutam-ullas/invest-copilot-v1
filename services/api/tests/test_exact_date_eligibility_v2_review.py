from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import exact_date_eligibility_v2_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def test_repository_review_validates_and_reexecutes_private_dates() -> None:
    assert review.load_and_validate_exact_date_eligibility_v2_review() == {
        "valid": True,
        "current_sealed_snapshot_accepted": True,
        "joint_anchor_count": 149,
        "exact_eligible_return_months": 148,
        "strategic_outer_folds": 3,
        "pit_outer_folds": 0,
        "reusable_authoritative_foundation_accepted": False,
        "open_P1_findings": 3,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_all_reviewed_packages_and_private_date_sources_are_hash_closed() -> None:
    payload = _payload()
    assert len(payload["bindings"]) == 20
    for binding in payload["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_nuanced_verdict_and_zero_authority_are_preserved() -> None:
    payload = _payload()
    verdict = payload["verdict"]
    assert verdict["current_sealed_data_execution_snapshot_accepted"] is True
    assert verdict["joint_149_anchor_result_accepted_as_independently_reproduced"] is True
    assert verdict["joint_148_return_month_result_accepted_as_independently_reproduced"] is True
    assert verdict["reusable_authoritative_exact_date_foundation_accepted"] is False
    assert verdict["maximum_obtainable_history_established"] is False
    assert payload["severity_counts"] == {"P0": 0, "P1": 3, "P2": 1, "P3": 0}
    assert all(value is False for value in payload["preserved_authority"].values())


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="authoritative_foundation_accepted"), "identity"),
        (lambda p: p.update(owner_profile_id="other"), "identity"),
        (lambda p: p["bindings"].pop("DEXUSEU_attestation"), "binding registry"),
        (lambda p: p["bindings"]["exact_eligibility_v2_result"].update(role="other"), "binding identity"),
        (lambda p: p["review_boundary"].update(observation_price_NAV_return_or_FX_values_accessed=True), "review boundary"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["findings"][0].update(disposition="closed"), "findings"),
        (lambda p: p["independent_verification"].update(joint_anchor_count=150), "independent verification"),
        (lambda p: p["independent_verification"].update(DEXUSEU_nonfinite_row_count=1), "independent verification"),
        (lambda p: p["verdict"].update(reusable_authoritative_exact_date_foundation_accepted=True), "verdict"),
        (lambda p: p["verdict"].update(maximum_obtainable_history_established=True), "verdict"),
        (lambda p: p["required_successor_controls"].update(new_independent_review_required=False), "successor controls"),
        (lambda p: p["preserved_authority"].update(outcome_value_access_authorized=True), "authority"),
        (lambda p: p["preserved_authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_semantic_mutations_fail_after_canonical_rebind(
    monkeypatch, mutate, message: str
) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_exact_date_eligibility_v2_review(payload, reexecute=False)


def test_unrebound_mutation_fails_canonical_boundary() -> None:
    payload = _payload()
    payload["preserved_authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_exact_date_eligibility_v2_review(payload, reexecute=False)


def test_artifact_is_ascii_and_uses_exact_requested_path() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / (
        "docs/fund/stage3-stage4-exact-date-eligibility-v2-independent-review-2026-08-08.json"
    )
