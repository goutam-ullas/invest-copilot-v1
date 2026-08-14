"""Public-only validator for the independent V2 preregistration review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-independent-review-2026-08-08.json"
)
REVIEW_ARTIFACT_SHA256 = "0505e22cad105d06ddcbdeffa87e6f509e42267c56508b7f2a93c4b506bc1f0a"
REVIEWED_FILES = {
    "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-2026-08-08.json": (
        "f73a6d3aa6fd1f7dee840b8574a2762623d1e71135d585d19ef6bf550708dc41"
    ),
    "services/api/app/fund_policy/lower_data_hybrid_inference_prereg_v2.py": (
        "6cd9dfff4091703cc09e3b3cedc6a673de214a1a85cc844541111dd568375e13"
    ),
    "services/api/tests/test_lower_data_hybrid_inference_prereg_v2.py": (
        "f7690a906f4be58b78d8427bbccab4f4a27addc4a0cb5aee997257daa0bc0e63"
    ),
}
V1_REVIEW = {
    "path": "docs/fund/stage4-lower-data-hybrid-inference-prereg-v1-independent-review-2026-08-08.json",
    "sha256": "82ce8cfd9a9f1a54d671679085cc7e3ecd63d87bb5602dad9150eebba815eba5",
}
FALSE_AUTHORITY = {
    "static_runtime_construction_authorized",
    "optimizer_runtime_construction_authorized",
    "private_evidence_consumption_authorized",
    "expected_return_or_covariance_estimation_authorized",
    "optimizer_execution_authorized",
    "active_diagnostic_execution_authorized",
    "active_inference_or_admission_authorized",
    "bootstrap_or_inference_execution_authorized",
    "Pareto_owner_options_authorized",
    "empirical_candidate_selection_authorized",
    "policy_weights_approved",
    "mandate_amendment_approved",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}
V1_P1_FINDING_IDS = {
    "P1_results_blind_validator_crosses_the_private_replay_boundary",
    "P1_static_chronology_state_and_rebalance_priority_are_not_closed",
    "P1_forward_prior_estimator_and_numerics_are_not_reproducibly_complete",
    "P1_optimizer_turnover_state_is_incompatible_with_the_bound_v2_contract",
    "P1_active_real_input_timing_burn_in_and_matched_risk_path_are_not_executable",
    "P1_common_cost_and_tax_accounting_is_conflicting_and_can_double_count_product_fees",
    "P1_stationary_bootstrap_estimand_and_adaptive_path_treatment_are_not_frozen",
    "P1_active_multiplicity_and_economic_admission_conflict_with_bound_joint_v3",
    "P1_common_window_metrics_and_real_Pareto_contract_do_not_close",
}


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    value = json.loads(raw.decode("ascii"), object_pairs_hook=reject_duplicates)
    if not isinstance(value, dict):
        raise ValueError("review artifact must be a JSON object")
    return value


def verify_reviewed_files(*, repo_root: Path = REPO_ROOT) -> None:
    for relative_path, expected_sha256 in REVIEWED_FILES.items():
        actual = hashlib.sha256((repo_root / relative_path).read_bytes()).hexdigest()
        if actual != expected_sha256:
            raise ValueError(f"reviewed file hash differs: {relative_path}")
    v1_actual = hashlib.sha256((repo_root / V1_REVIEW["path"]).read_bytes()).hexdigest()
    if v1_actual != V1_REVIEW["sha256"]:
        raise ValueError("bound V1 review hash differs")


def load_and_validate(
    path: Path = REVIEW_PATH, *, repo_root: Path = REPO_ROOT
) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != REVIEW_ARTIFACT_SHA256:
        raise ValueError("V2 independent review exact bytes differ")
    payload = _strict_json(raw)
    if (
        payload.get("schema_version"),
        payload.get("artifact"),
        payload.get("owner_profile_id"),
    ) != (
        "1.0",
        "stage4_lower_data_hybrid_inference_prereg_v2_independent_review",
        "pilot_project_owner_personal_fund",
    ):
        raise ValueError("V2 review identity differs")

    verify_reviewed_files(repo_root=repo_root)
    if payload["bound_rejected_review"] != V1_REVIEW:
        raise ValueError("V1 rejected review binding differs")
    assessed = {
        item["v1_finding_id"] for item in payload["v1_P1_remediation_assessment"]
    }
    if assessed != V1_P1_FINDING_IDS or len(payload["v1_P1_remediation_assessment"]) != 9:
        raise ValueError("not all nine V1 P1 findings are assessed exactly once")

    counted = {severity: 0 for severity in ("P0", "P1", "P2")}
    for finding in payload["findings"]:
        counted[finding["severity"]] += 1
    if counted != payload["severity_counts"] or counted != {"P0": 0, "P1": 3, "P2": 4}:
        raise ValueError("review severity counts differ")

    verdict = payload["verdict"]
    if any(
        verdict[key] is not False
        for key in (
            "mathematical_and_numerical_contract_accepted",
            "static_runtime_construction_may_proceed",
            "optimizer_runtime_construction_may_proceed",
            "combined_static_optimizer_runtime_construction_may_proceed",
            "private_evidence_consumption_may_proceed",
            "inference_or_candidate_evaluation_may_proceed",
            "policy_allocation_capital_order_or_trade_authority_granted",
        )
    ):
        raise ValueError("review verdict opened a rejected path")
    authority = payload["authority"]
    if authority["independent_review_complete"] is not True:
        raise ValueError("independent review completion differs")
    if authority["results_blind_v3_remediation_design_authorized"] is not True:
        raise ValueError("results-blind remediation authority differs")
    if any(authority[key] is not False for key in FALSE_AUTHORITY):
        raise ValueError("runtime or investment authority opened")

    return {
        "valid": True,
        "P0": 0,
        "P1": 3,
        "P2": 4,
        "static_optimizer_runtime_construction_may_proceed": False,
        "private_evidence_consumption_may_proceed": False,
        "results_blind_v3_remediation_design_may_proceed": True,
        "trades_authorized": False,
    }
