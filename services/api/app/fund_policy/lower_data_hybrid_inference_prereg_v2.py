"""Metadata-only validator for lower-data hybrid inference preregistration v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-2026-08-08.json"
ARTIFACT_SHA256 = "f73a6d3aa6fd1f7dee840b8574a2762623d1e71135d585d19ef6bf550708dc41"
FALSE_AUTHORITY = {
    "runtime_construction_authorized",
    "private_evidence_access_authorized",
    "inference_execution_authorized",
    "active_admission_authorized",
    "Pareto_owner_options_authorized",
    "empirical_candidate_selection_authorized",
    "policy_weights_approved",
    "mandate_amendment_approved",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("v2 preregistration exact bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (
        payload.get("schema_version"), payload.get("artifact"), payload.get("owner_profile_id")
    ) != ("2.0", "stage4_lower_data_hybrid_inference_prereg_v2", "pilot_project_owner_personal_fund"):
        raise ValueError("v2 preregistration identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("v2 preregistration binding differs")
    if payload["review_boundary"] != {
        "validation_mode": "metadata_only_perform_replay_false",
        "private_observation_values_accessed": False,
        "runtime_or_inference_executed": False,
        "results_used_to_change_method": False,
    }:
        raise ValueError("results-blind boundary differs")
    scope = payload["scope"]
    if (scope["joint_returns"], scope["prior_months"], scope["strictly_forward_origins"]) != (182, 60, 122):
        raise ValueError("v2 sample identity differs")
    if scope["five_active_candidates"] != "retrospective_diagnostic_only_not_admission_or_owner_option_evidence":
        raise ValueError("active authority differs")
    if not payload["optimizer_state"]["v2_grid_objective_constraints_and_tie_break_unchanged"]:
        raise ValueError("optimizer v2 semantics differ")
    if payload["cost_tax"]["additional_product_fee_deduction"] != 0:
        raise ValueError("product fees would be double counted")
    if payload["inference_and_options"]["Pareto_v3_execution"] is not False:
        raise ValueError("Pareto execution opened")
    authority = payload["authority"]
    if authority["lower_data_method_preregistered"] is not True:
        raise ValueError("v2 method is not preregistered")
    if any(authority[key] is not False for key in FALSE_AUTHORITY):
        raise ValueError("runtime or capital authority opened")
    return {
        "valid": True,
        "metadata_only_validation": True,
        "forward_origins": 122,
        "static_optimizer_runtime_scope_only": True,
        "active_admission_authorized": False,
        "Pareto_owner_options_authorized": False,
        "trades_authorized": False,
    }
