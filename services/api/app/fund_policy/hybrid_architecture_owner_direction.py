"""Owner-directed supersession and hybrid-method remediation gate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-architecture-owner-direction-2026-08-08.json"
ARTIFACT_SHA256 = "0af3510962248e9e04ed0de3cbbe6ab0a8411d75f54d4a1dd0f158629e72641c"
DECISION = {
    "single_baseline_v1_owner_consideration_withdrawn": True,
    "single_baseline_v1_owner_accepted": False,
    "hybrid_v2_rejection_accepted_as_remediation_input": True,
    "multi_risk_frontier_required": True,
    "matched_risk_active_strategy_research_required": True,
    "risk_tolerance_must_be_informed_by_owner_ready_tradeoff_options": True,
    "static_strategy_may_not_be_assumed_to_be_the_winner": True,
    "all_foundational_methods_must_be_frozen_before_outcome_access": True,
}
AUTHORITY = {
    "methodology_remediation_authorized": True,
    "outcome_access_authorized": False,
    "optimizer_execution_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("owner direction exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    if set(payload) != {"schema_version", "artifact", "as_of_date", "owner_profile_id", "decision_source", "decision", "bindings", "authority"}:
        raise ValueError("owner direction schema differs")
    if (payload["schema_version"], payload["artifact"], payload["owner_profile_id"]) != ("1.0", "stage4_hybrid_architecture_owner_direction", "pilot_project_owner_personal_fund"):
        raise ValueError("owner direction identity differs")
    if payload["decision"] != DECISION or payload["authority"] != AUTHORITY:
        raise ValueError("owner direction semantics differ")
    for binding in payload["bindings"].values():
        path = repo_root / binding["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("owner direction binding differs")
    return {"valid": True, "v1_withdrawn": True, "hybrid_remediation_authorized": True, "outcome_access_authorized": False}


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())
