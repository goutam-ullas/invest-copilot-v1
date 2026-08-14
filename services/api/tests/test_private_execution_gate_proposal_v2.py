from __future__ import annotations

import json

from app.fund_policy import private_execution_gate_proposal_v2 as gate


def test_v2_requests_only_executor_construction_and_review_authority():
    assert gate.load_and_validate() == {"valid": True, "owner_decision_scope": "executor_construction_and_review_only", "private_access_now": False, "real_execution_now": False, "result_use_now": False, "trades": False}


def test_future_second_gate_binds_exact_executor_schema_review_and_owner_hashes():
    payload = json.loads(gate.PROPOSAL_PATH.read_text(encoding="ascii"))
    bindings = set(payload["future_second_access_gate_must_bind"])
    assert {"executor_source_SHA256", "executor_tests_SHA256", "private_result_schema_SHA256", "public_receipt_schema_SHA256", "executor_independent_review_SHA256", "owner_executor_construction_acceptance_SHA256"} <= bindings


def test_public_receipt_is_hash_only_and_result_use_requires_clean_review_and_owner():
    payload = json.loads(gate.PROPOSAL_PATH.read_text(encoding="ascii"))
    protocol = payload["future_deterministic_protocol"]
    assert protocol["public_receipt_outcome_counts_metrics_weights_rankings_timestamps"] is False
    assert protocol["timestamp_in_hashed_result_or_receipt"] is False
    assert protocol["private_result_serialization"].startswith("ASCII_JSON_sort_keys_true")
    result_gate = payload["future_post_result_use_gate"]
    assert result_gate["required_review_verdict"] == "zero_P0_and_zero_P1"
    assert result_gate["required_owner_acceptance_after_clean_result_review"] is True
    assert result_gate["candidate_comparison_or_result_use_before_owner_acceptance"] is False
