"""Metadata-only validator for executor-construction gate proposal v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
PROPOSAL_PATH = REPO_ROOT / "docs/fund/stage4-private-execution-gate-proposal-v2-2026-08-08.json"
PROPOSAL_SHA256 = "0539f5cba2ee38bdd818671022fc3bf4e9452d5196266f8aa92df6d45d231b4f"


def load_and_validate():
    raw = PROPOSAL_PATH.read_bytes()
    if PROPOSAL_SHA256 == "TO_BE_BOUND" or hashlib.sha256(raw).hexdigest() != PROPOSAL_SHA256:
        raise ValueError("v2 gate proposal bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (payload.get("schema_version"), payload.get("artifact")) != ("2.0", "stage4_private_execution_gate_proposal_v2"):
        raise ValueError("v2 gate proposal identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("v2 gate binding differs")
    decision = payload["owner_decision_requested_after_clean_review"]
    if decision["private_path_access"] is not False or decision["private_evidence_consumption"] is not False or decision["real_execution_or_inference"] is not False:
        raise ValueError("owner construction decision scope opened")
    receipt = payload["future_deterministic_protocol"]
    if receipt["public_receipt_outcome_counts_metrics_weights_rankings_timestamps"] is not False or receipt["timestamp_in_hashed_result_or_receipt"] is not False:
        raise ValueError("future public receipt leaks outcomes")
    result_gate = payload["future_post_result_use_gate"]
    if result_gate["required_review_verdict"] != "zero_P0_and_zero_P1" or result_gate["required_owner_acceptance_after_clean_result_review"] is not True or result_gate["candidate_comparison_or_result_use_before_owner_acceptance"] is not False:
        raise ValueError("post-result gate differs")
    if any(value is not False for value in payload["current_review_boundary"].values()):
        raise ValueError("v2 results-blind boundary opened")
    authority = payload["current_authority"]
    if authority["executor_construction_gate_proposed"] is not True or any(value is not False for key, value in authority.items() if key != "executor_construction_gate_proposed"):
        raise ValueError("v2 current authority opened")
    return {"valid": True, "owner_decision_scope": "executor_construction_and_review_only", "private_access_now": False, "real_execution_now": False, "result_use_now": False, "trades": False}


__all__ = ["load_and_validate"]
