"""Validate the results-blind 182-month hybrid inference preregistration."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import reviewed_real_evidence_gate_v1 as evidence_gate


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v1-2026-08-08.json"
ARTIFACT_SHA256 = "b1a8ab67ce5dd60c3bff4d8182edcea1fb0c971995f9e3a56bdf7cc81860eb4a"
FALSE_AUTHORITY_KEYS = {
    "real_evidence_runtime_consumption_authorized",
    "expected_return_or_covariance_estimation_authorized",
    "optimizer_execution_authorized",
    "active_inference_authorized",
    "Pareto_owner_options_authorized",
    "empirical_candidate_selection_authorized",
    "policy_weights_approved",
    "mandate_amendment_approved",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError(f"duplicate JSON key: {key}")
            value[key] = item
        return value

    payload = json.loads(raw.decode("ascii"), object_pairs_hook=pairs)
    if not isinstance(payload, dict):
        raise ValueError("lower-data preregistration must be a JSON object")
    return payload


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("lower-data preregistration exact bytes differ")
    payload = _strict_json(raw)
    if (
        payload.get("schema_version"),
        payload.get("artifact"),
        payload.get("owner_profile_id"),
    ) != ("1.0", "stage4_lower_data_hybrid_inference_prereg_v1", "pilot_project_owner_personal_fund"):
        raise ValueError("lower-data preregistration identity differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("lower-data preregistration binding differs")
    gate = evidence_gate.load_and_validate(repo_root=repo_root)
    if gate["joint_return_count"] != 182 or not gate["lower_data_method_development_authorized"]:
        raise ValueError("reviewed evidence gate differs")
    timing = payload["sample_and_timing"]
    if (
        timing["exact_joint_return_count"],
        timing["minimum_prior_months"],
        timing["common_forward_evaluation_months"],
        timing["five_fold_equivalence_claimed"],
    ) != (182, 60, 122, False):
        raise ValueError("lower-data timing differs")
    universe = payload["candidate_universe"]
    if universe["candidate_count"] != 15 or len(universe["anchor_ids"]) != 5 or len(universe["families"]) != 3:
        raise ValueError("candidate universe differs")
    if payload["forward_prior_estimator"]["future_or_current_origin_rows_permitted"] is not False:
        raise ValueError("lookahead opened")
    if payload["uncertainty_and_inference"]["active_multiplicity"] != "Holm_step_down_familywise_alpha_0.05_across_five_active_hypotheses":
        raise ValueError("active multiplicity differs")
    mandate = payload["Pareto_and_mandate"]
    if not mandate["above_10_percent_candidates_evaluated"] or mandate["automatic_winner_or_single_utility_score"] is not False:
        raise ValueError("risk-option method differs")
    authority = payload["authority"]
    if authority["lower_data_method_preregistered"] is not True:
        raise ValueError("method preregistration status differs")
    if any(authority[key] is not False for key in FALSE_AUTHORITY_KEYS):
        raise ValueError("runtime or capital authority opened")
    return {
        "valid": True,
        "candidate_count": 15,
        "forward_evaluation_months": 122,
        "five_fold_equivalence": False,
        "above_10_percent_candidates_evaluated": True,
        "runtime_inference_authorized": False,
        "trades_authorized": False,
    }
