from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import hybrid_foundation_manifest_v3_review as review


def _payload():
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def test_exact_review_rejects_owner_consideration_and_preserves_every_authority():
    assert review.load_and_validate() == {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 5,
        "P2_findings": 2,
        "owner_consideration_authorized": False,
        "outcome_access_authorized": False,
        "real_prior_access_authorized": False,
        "optimizer_execution_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }
    assert all(value is False for value in _payload()["preserved_authority"].values())


def test_review_rechecks_manifest_validator_tests_checklist_and_all_18_bound_files():
    payload = _payload()
    assert len(payload["reviewed_foundation"]) == 4
    assert len(payload["bound_packages"]) == 18
    for binding in (*payload["reviewed_foundation"].values(), *payload["bound_packages"].values()):
        raw = (review.REPO_ROOT / binding["path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == binding["sha256"]


def test_six_required_P1_dispositions_do_not_overstate_closure():
    dispositions = _payload()["required_P1_remediation_disposition"]
    assert list(dispositions) == [
        "authoritative_v1_supersession",
        "no_uncalibrated_volatility_or_10_percent_ambiguity",
        "exact_executable_active_timing_hysteresis_cost_and_matched_risk",
        "optimizer_fully_frozen_before_outcomes_with_dependency_failure_closed",
        "deterministic_Pareto_construction",
        "corrected_joint_multiplicity_and_economic_admission",
    ]
    assert list(dispositions.values())[:2] == ["closed", "closed"]
    assert all(value.startswith("not_closed") for value in list(dispositions.values())[2:])


def test_active_rule_hashes_are_correct_but_package_candidate_identities_are_not():
    payload = _payload()
    manifest = json.loads((review.REPO_ROOT / payload["reviewed_foundation"]["manifest"]["path"]).read_text(encoding="ascii"))
    joint = json.loads((review.REPO_ROOT / manifest["packages"]["joint_inference_artifact"]["path"]).read_text(encoding="ascii"))
    static = json.loads((review.REPO_ROOT / manifest["packages"]["static_frontier_artifact"]["path"]).read_text(encoding="ascii"))
    shadow = joint["prospective_shadow_gate"]
    assert shadow["challenger_rule_identity_sha256"] == review.derive_rule_identity(review.ACTIVE_RULE_ID)
    assert shadow["reference_rule_identity_sha256"] == review.derive_rule_identity(review.REFERENCE_RULE_ID)
    assert set(static["anchors"]).isdisjoint(joint["complete_trial_ledger"]["ordered_trial_ids"])


def test_manifest_optimizer_denial_conflicts_with_nested_synthetic_execution_grant():
    payload = _payload()
    manifest = json.loads((review.REPO_ROOT / payload["reviewed_foundation"]["manifest"]["path"]).read_text(encoding="ascii"))
    optimizer = json.loads((review.REPO_ROOT / manifest["packages"]["optimizer_artifact"]["path"]).read_text(encoding="ascii"))
    assert manifest["authority"]["optimizer_execution_authorized"] is False
    assert optimizer["authority"]["synthetic_optimizer_execution_authorized_when_dependencies_present"] is True


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["preserved_authority"].update(owner_consideration_authorized=True),
        lambda p: p["preserved_authority"].update(outcome_access_authorized=True),
        lambda p: p["preserved_authority"].update(real_prior_access_authorized=True),
        lambda p: p["preserved_authority"].update(optimizer_execution_authorized=True),
        lambda p: p["preserved_authority"].update(policy_weights_approved=True),
        lambda p: p["preserved_authority"].update(active_overlay_approved=True),
        lambda p: p["preserved_authority"].update(instrument_selection_authorized=True),
        lambda p: p["preserved_authority"].update(allocation_authorized=True),
        lambda p: p["preserved_authority"].update(capital_deployment_authorized=True),
        lambda p: p["preserved_authority"].update(orders_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
        lambda p: p["verdict"].update(exact_foundation_accepted_for_owner_consideration=True),
        lambda p: p["verdict"].update(all_six_v2_P1_remediations_closed=True),
        lambda p: p["required_P1_remediation_disposition"].update(deterministic_Pareto_construction="closed"),
    ],
)
def test_semantic_authority_or_disposition_escalation_fails_without_full_file_hash(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(review.HybridFoundationReviewError):
        review.validate_review_semantics(payload)


def test_exact_byte_duplicate_key_nonfinite_and_unsafe_path_inputs_fail_closed(tmp_path):
    with pytest.raises(review.HybridFoundationReviewError, match="exact artifact"):
        review.validate_raw(review.DEFAULT_PATH.read_bytes() + b"\n")
    with pytest.raises(review.HybridFoundationReviewError, match="duplicate"):
        review._strict_json(b'{"a":1,"a":2}')
    with pytest.raises(review.HybridFoundationReviewError, match="non-finite"):
        review._strict_json(b'{"a":NaN}')
    with pytest.raises(review.HybridFoundationReviewError, match="unsafe"):
        review._read_beneath(tmp_path, "../outside")
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="ascii")
    (tmp_path / "link.json").symlink_to(target)
    with pytest.raises(OSError):
        review._read_beneath(tmp_path, "link.json")
