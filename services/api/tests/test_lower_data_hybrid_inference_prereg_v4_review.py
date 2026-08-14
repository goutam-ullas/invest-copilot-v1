from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import lower_data_hybrid_inference_prereg_v4_review as review


def _canonical_payload():
    return json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))


def _validate_mutation(payload):
    return review.validate_review(
        payload,
        require_exact_canonical=False,
        verify_bound_files=False,
    )


def test_v4_review_accepts_only_results_blind_runtime_construction():
    assert review.load_and_validate_review() == {
        "valid": True,
        "verdict": "accepted_for_results_blind_ten_candidate_runtime_construction_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 6,
        "both_v3_P1_findings_closed": True,
        "ten_candidate_runtime_construction_may_proceed_results_blind": True,
        "private_evidence_consumption_authorized": False,
        "runtime_execution_or_inference_authorized": False,
        "candidate_selection_authorized": False,
        "trades_authorized": False,
    }


def test_v4_review_verifies_exact_public_bindings_without_private_access():
    review.verify_public_bindings()
    payload = _canonical_payload()
    assert all(value is False for value in payload["review_boundary"].values())
    assert payload["bound_v3_rejection"]["sha256"] == review.BOUND_V3_REJECTION[1]


def test_v4_review_closes_both_v3_P1_findings():
    payload = _canonical_payload()
    assessments = payload["v3_P1_remediation_assessment"]
    assert {item["v3_finding_id"] for item in assessments} == review.V3_P1_FINDING_IDS
    assert all(item["disposition"].startswith("closed") for item in assessments)
    assert payload["severity_counts"] == {"P0": 0, "P1": 0, "P2": 6}


def test_v4_review_rejects_a_reopened_v3_P1():
    payload = copy.deepcopy(_canonical_payload())
    payload["v3_P1_remediation_assessment"][0]["disposition"] = "open"
    with pytest.raises(review.LowerDataHybridInferencePreregV4ReviewError):
        _validate_mutation(payload)


def test_v4_review_rejects_private_or_inference_authority():
    payload = copy.deepcopy(_canonical_payload())
    payload["authority"]["private_evidence_consumption_authorized"] = True
    with pytest.raises(review.LowerDataHybridInferencePreregV4ReviewError):
        _validate_mutation(payload)

    payload = copy.deepcopy(_canonical_payload())
    payload["verdict"]["runtime_execution_or_inference_may_proceed"] = True
    with pytest.raises(review.LowerDataHybridInferencePreregV4ReviewError):
        _validate_mutation(payload)


def test_v4_review_rejects_downgraded_or_missing_findings():
    payload = copy.deepcopy(_canonical_payload())
    payload["findings"][0]["severity"] = "P3"
    with pytest.raises(review.LowerDataHybridInferencePreregV4ReviewError):
        _validate_mutation(payload)

    payload = copy.deepcopy(_canonical_payload())
    payload["findings"].pop()
    with pytest.raises(review.LowerDataHybridInferencePreregV4ReviewError):
        _validate_mutation(payload)


def test_v4_review_rejects_changed_public_registry():
    payload = copy.deepcopy(_canonical_payload())
    payload["reviewed_files"]["validator"]["sha256"] = "0" * 64
    with pytest.raises(review.LowerDataHybridInferencePreregV4ReviewError):
        _validate_mutation(payload)


def test_v4_review_keeps_active_selection_and_trades_closed():
    payload = _canonical_payload()
    verdict = payload["verdict"]
    assert verdict["active_runtime_construction_or_execution_may_proceed"] is False
    assert verdict["candidate_evaluation_comparison_or_selection_may_proceed"] is False
    assert verdict["Pareto_or_owner_options_may_proceed"] is False
    assert verdict["policy_allocation_capital_order_or_trade_authority_granted"] is False
