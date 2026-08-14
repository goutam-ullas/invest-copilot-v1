"""Metadata-only validator for the proposed one-panel private execution gate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
PROPOSAL_PATH = REPO_ROOT / "docs/fund/stage4-private-execution-gate-proposal-v1-2026-08-08.json"
PROPOSAL_SHA256 = "4f84d4a464ea73e1a4505493f91b2fb9e597c991d6fb7ad774da907ed154daf6"


def load_and_validate():
    raw = PROPOSAL_PATH.read_bytes()
    if PROPOSAL_SHA256 == "TO_BE_BOUND" or hashlib.sha256(raw).hexdigest() != PROPOSAL_SHA256:
        raise ValueError("private execution gate proposal bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (payload.get("schema_version"), payload.get("artifact")) != ("1.0", "stage4_private_execution_gate_proposal_v1"):
        raise ValueError("private execution gate proposal identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("private execution gate binding differs")
    proposed = payload["proposed_private_authority_after_both_gates"]
    if proposed["active_candidates"] != 0 or proposed["method_or_input_change_after_access"] != "forbidden_requires_new_results_blind_successor":
        raise ValueError("private execution scope differs")
    if payload["execution_and_output_protocol"]["result_use_before_post_execution_independent_review"] != "prohibited":
        raise ValueError("result-use gate opened")
    if any(value is not False for value in payload["current_review_boundary"].values()):
        raise ValueError("results-blind proposal boundary opened")
    authority = payload["current_authority"]
    if authority["gate_proposal_declared"] is not True or any(value is not False for key, value in authority.items() if key != "gate_proposal_declared"):
        raise ValueError("current private or capital authority opened")
    return {"valid": True, "owner_acceptance_required": True, "private_access_now": False, "real_execution_now": False, "selection_now": False, "trades": False}


__all__ = ["load_and_validate"]
