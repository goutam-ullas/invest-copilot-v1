from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import proxy_extension_requirements_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_canonical_review_rejects_candidate_acceptance() -> None:
    assert review.load_and_validate_proxy_extension_requirements_review() == {
        "valid": True,
        "verdict": "rejected",
        "strategic_v3_minimum": 172,
        "strategic_v3_folds_at_182": 5,
        "older_design_robustness_target": 208,
        "older_design_additional_months": 26,
        "PIT_eligible_target": 213,
        "PIT_additional_months_from_ceiling": 31,
        "all_gates_closed": True,
    }
    assert review.canonical_hash(_payload()) == review.CANONICAL_SHA256


def test_every_bound_file_matches_exact_bytes() -> None:
    for binding in _payload()["bindings"].values():
        path = review.REPO_ROOT / binding["path"]
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_arithmetic_distinguishes_current_v3_from_optional_older_design() -> None:
    arithmetic = _payload()["arithmetic_disposition"]
    assert arithmetic["current_strategic_v3"]["minimum_full_common_months_for_five_date_only_outer_folds"] == 172
    assert arithmetic["current_strategic_v3"]["complete_outer_folds_at_N_182"] == 5
    assert arithmetic["current_strategic_v3"]["additional_months_required_for_calendar_feasibility_at_N_182"] == 0
    assert arithmetic["older_strategic_design"]["minimum_full_common_months_for_five_date_only_outer_folds"] == 208
    assert arithmetic["older_strategic_design"]["additional_months_relative_to_N_182"] == 26
    assert arithmetic["PIT_design"]["minimum_eligible_full_common_months_for_three_strictly_isolated_folds"] == 213
    assert arithmetic["PIT_design"]["additional_eligible_months_relative_to_N_182_ceiling"] == 31


def test_all_authority_gates_are_closed() -> None:
    assert set(_payload()["authority"].values()) == {False}


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(status="accepted"), "identity"),
        (lambda p: p.update(owner_profile_id="other"), "identity"),
        (lambda p: p["bindings"]["strategic_v3_json"].update(role="unbound"), "bindings"),
        (lambda p: p["review_boundary"].update(web_accessed=True), "no-access boundary"),
        (lambda p: p["severity_counts"].update(P1=0), "severity counts"),
        (lambda p: p["verdict"].update(accepted_as_metadata_only_RFI_requirements_foundation=True), "verdict"),
        (lambda p: p["arithmetic_disposition"]["current_strategic_v3"].update(minimum_full_common_months_for_five_date_only_outer_folds=208), "arithmetic disposition"),
        (lambda p: p["arithmetic_disposition"]["older_strategic_design"].update(status="current_minimum"), "arithmetic disposition"),
        (lambda p: p["arithmetic_disposition"]["PIT_design"].update(target_interpretation="before_exclusions"), "arithmetic disposition"),
        (lambda p: p["findings"]["semantic_RFI_validation_is_incomplete"].update(severity="P3"), "finding semantics"),
        (lambda p: p["accepted_components"].update(calendar_extension_does_not_imply_independent_regimes=False), "accepted components"),
        (lambda p: p["successor_requirements"].pop(), "successor requirements"),
        (lambda p: p["authority"].update(RFI_drafting_authorized=True), "authority"),
        (lambda p: p["authority"].update(provider_contact_authorized=True), "authority"),
        (lambda p: p["authority"].update(series_or_provider_value_access_authorized=True), "authority"),
        (lambda p: p["authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_semantic_mutations_fail_after_intentional_canonical_rebind(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_proxy_extension_requirements_review(payload)


def test_unrebound_mutation_fails_at_canonical_boundary() -> None:
    payload = _payload()
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_proxy_extension_requirements_review(payload)


def test_review_artifact_is_ascii_and_uses_requested_path() -> None:
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    assert review.DEFAULT_PATH == review.REPO_ROOT / "docs/fund/stage3-stage4-proxy-extension-requirements-independent-review-2026-08-07.json"
