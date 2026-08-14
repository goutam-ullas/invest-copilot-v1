"""Code-controlled gate for the reviewed 182-month real evidence identity."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import canonical_real_evidence_v1_review as evidence_review


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-reviewed-real-evidence-gate-v1-2026-08-08.json"
ARTIFACT_SHA256 = "bd948d058e6e48dd8a73c42c7ff42efe29e7f5f31a95afb2dff7f5dad7b4fc54"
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

    payload = json.loads(
        raw.decode("ascii"),
        object_pairs_hook=pairs,
        parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)),
    )
    if not isinstance(payload, dict):
        raise ValueError("reviewed evidence gate must be a JSON object")
    return payload


def load_and_validate(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT, perform_replay: bool = True
) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("reviewed evidence gate exact bytes differ")
    payload = _strict_json(raw)
    if (
        payload.get("schema_version"),
        payload.get("artifact"),
        payload.get("owner_profile_id"),
    ) != ("1.0", "stage4_reviewed_real_evidence_gate_v1", "pilot_project_owner_personal_fund"):
        raise ValueError("reviewed evidence gate identity differs")
    for binding in payload["bindings"].values():
        bound = repo_root / binding["path"]
        if hashlib.sha256(bound.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("reviewed evidence gate binding differs")
    review = evidence_review.load_validate_and_accept(
        repo_root=repo_root, perform_replay=perform_replay
    )
    if review["P0_findings"] != 0 or review["P1_findings"] != 0:
        raise ValueError("reviewed evidence has blocking findings")
    identity = payload["accepted_input_identity"]
    if (
        identity["joint_anchor_count"],
        identity["joint_return_count"],
        identity["forward_prior_origin_count"],
        identity["sample_class"],
        identity["five_fold_equivalence"],
    ) != (183, 182, 122, "lower_data_research_only", False):
        raise ValueError("reviewed input identity differs")
    next_gate = payload["next_method_gate"]
    if next_gate["caller_supplied_rows_paths_hashes_or_reviews_permitted"] is not False:
        raise ValueError("caller evidence identity opened")
    if next_gate["expected_return_covariance_optimizer_active_or_Pareto_execution_before_method_review"] is not False:
        raise ValueError("pre-review inference opened")
    authority = payload["authority"]
    if authority["reviewed_real_evidence_identity_accepted"] is not True:
        raise ValueError("reviewed evidence identity is not accepted")
    if authority["lower_data_inference_method_development_authorized"] is not True:
        raise ValueError("lower-data method development is not authorized")
    if any(authority[key] is not False for key in FALSE_AUTHORITY_KEYS):
        raise ValueError("runtime, policy, or capital authority opened")
    return {
        "valid": True,
        "reviewed_real_evidence_identity_accepted": True,
        "joint_return_count": 182,
        "lower_data_method_development_authorized": True,
        "real_evidence_runtime_consumption_authorized": False,
        "optimizer_execution_authorized": False,
        "trades_authorized": False,
    }


def consume_real_evidence() -> None:
    """Remain closed until a separately reviewed inference successor is bound."""
    load_and_validate()
    raise RuntimeError(
        "real evidence runtime consumption remains closed pending results-blind lower-data method review"
    )
